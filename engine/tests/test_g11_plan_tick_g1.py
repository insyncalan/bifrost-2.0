"""Row 2046 (G11): the checks a review found missing: a real overlapping run, a plan swapped between the read and the writes, a row that ends NOT CHECKED keeps its old rank fields, the stop file between two row writes. Helpers are in test_g11_plan_tick.py."""
import hashlib
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, CLEAN, SUMMARY, hint, ledger, row, slurp, tool  # noqa: E402

ROWS = {"10": row(1), "20": row(0)}
PLAN = {"10": hint(), "20": hint()}


class OverlappingRuns(Base):
    def test_second_run_started_while_the_first_holds_the_lock_exits_busy_and_writes_nothing(self):
        self.put_log([CLEAN] * 3)
        kv1, kv2 = ledger(ROWS), ledger(ROWS)
        real, inner, reads = tool().read_plan, {}, []

        def read(path):
            reads.append(path)
            if len(reads) == 2:      # the first run's read under its lock: the second run starts here, before the first logs "apply started"
                out2 = []
                inner["code"] = tool().main(["--state-dir", self.sd, "--plan", self.plan, "--apply"], ledger=kv2[0], now=self.now(), out=out2.append)
                inner["out"] = out2
                inner["log"] = slurp(self.log_path())
            return real(path)
        with mock.patch.object(tool(), "read_plan", read):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True, kv=kv1)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(reads), 3, reads)      # run 1: before the lock + under it; run 2: before the lock only, it never reads under a lock it does not hold
        self.assertEqual(inner["code"], 0)
        self.assertEqual(inner["out"], ["plan-tick busy: another run holds the lock, nothing done"])
        self.assertEqual((kv2[1].calls, kv2[2].updates), ([], []))
        self.assertEqual(inner["log"], ("\n".join([CLEAN] * 3) + "\n").encode())      # the second run logged nothing
        self.assertEqual(sorted(self.written(g)), ["10", "20"])      # the first run was not disturbed

    def now(self):
        import test_g11_plan_tick as t
        return t.NOW


class PlanSwappedAfterTheRead(Base):
    def test_plan_swapped_while_the_lock_is_held_writes_and_logs_only_the_bytes_that_were_read(self):
        plan_a, plan_b = PLAN, {"10": hint(), "20": hint(["10"], ["x.py"])}
        self.put_plan(plan_a)
        sha_a = hashlib.sha256(slurp(self.plan)).hexdigest()
        self.put_log([json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": "x plan=" + sha_a})] * 3)
        real, calls = tool().clean_dry_runs, []

        def swap(*a, **k):
            r = real(*a, **k)
            calls.append(r)
            if len(calls) == 2:      # the gate under the lock: the bytes are read, the file changes now
                self.put_plan(plan_b)
            return r
        with mock.patch.object(tool(), "clean_dry_runs", swap):
            code, out, g, b = self.run_tool(ROWS, None, apply=True)
        self.assertEqual((code, calls), (0, [True, True]), out)
        w = self.written(g)
        self.assertEqual(sorted(w), ["10", "20"])      # the writes happened: not a refused run
        self.assertEqual([w[t]["depends_on"] for t in ("10", "20")], [[], []])
        self.assertEqual([w[t]["files_likely"] for t in ("10", "20")], [[], []])
        self.assertEqual(self.log_entries()[-1]["summary"].rsplit(" plan=", 1)[1], sha_a)


class StaleRank(Base):
    def test_a_stage_1_row_that_ends_not_checked_is_not_written_and_keeps_its_old_rank_fields(self):
        stale = dict(row(1, "P0"), rank=0, build_order=1, parallel_group=1, depends_on=[], files_likely=[], rank_reason="old", rank_at="2026-11-01 10:00")
        rows = {"10": stale, "20": row(1, "P1")}
        code, out, g, b = self.run_apply(rows, {"20": hint()})      # no plan entry for 10: NOT CHECKED
        self.assertEqual(code, 2)
        self.assertTrue([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")], out)
        self.assertEqual(sorted(self.written(g)), ["20"])      # 10 is not written: it keeps its old rank fields, so rank 0 is held twice until the next run (the install doc says so)
        self.assertEqual((self.written(g)["20"]["rank"], b.row("10")["rank"]), (0, 0))


class StopBetweenWrites(Base):
    def test_stop_file_created_after_the_first_row_write_stops_the_next_write(self):
        rows = {"10": row(1, "P0"), "20": row(1, "P1"), "30": row(1, "P2")}
        k, g, b = ledger(rows)
        real = g.write

        async def write(bk, key, new, **kw):
            r = await real(bk, key, new, **kw)
            if key == "10":
                open(self.stop_path(), "w").close()
            return r
        g.write = write
        code, out, g, b = self.run_apply(rows, {t: hint() for t in rows}, kv=(k, g, b))
        self.assertEqual(sorted(self.written(g)), ["10"])      # 20 and 30 are not written
        self.assertEqual(code, 2)
        self.assertTrue([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")], out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "1", "1"))


if __name__ == "__main__":
    unittest.main()
