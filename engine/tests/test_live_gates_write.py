"""live_gates writer: the guarded write helper (a recording callable for guard.write, no bucket) and the --kv CLI of tools/live_gates_write.py."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, live_gates as lg  # noqa: E402
import live_gates_write  # noqa: E402

HEAD = "a" * 40


def row(**kw):
    return dict(dict(row=1, stage=4, pr=12, owner="Owner-x", title="t"), **kw)


def facts(**kw):
    f = dict(pr=12, head_sha=HEAD, merge_state="CLEAN", pr_author="Builder",
             checks=dict(runs=[["Tests passed", "success", 5], ["Scan", "success", 5], ["bifrost-point-map", "success", 5]], statuses=[["argos", "success", 5]]),
             reads=[dict(id=1, user=dict(login="Reader"), body="READ 12 aaaaaaaa APPROVE (Reader, x)", created_at="2020-01-01T00:00:00Z")])
    f.update(kw)
    return f


class Rec:
    """records every guard.write call; keeps the row of the owning Kvl up to date like a real write would."""
    def __init__(self, owner):
        self.calls, self.owner = [], owner

    async def __call__(self, b, key, new, **kw):
        self.calls.append((b, key, new, kw))
        self.owner.r = new
        self.owner.rev += 1
        return self.owner.rev


class Kvl:
    """Only what the helper reads: get(), b, guard.write, log_path, _run (a plain object, not a bucket)."""
    def __init__(self, rw, rev=7):
        self.r, self.rev, self.b, self.log_path = rw, rev, "BUCKET", "LOG"
        self.guard = type("G", (), {})()
        self.guard.write = Rec(self)

    def get(self, t):
        return (self.r, self.rev) if self.r is not None else None

    def _run(self, c):
        import asyncio
        return asyncio.run(c)

    def close(self):
        self.closed = True


class Helper(unittest.TestCase):
    def test_apply_calls_guard_write_once_stage_and_fields_untouched(self):
        base = row(sub_state="qa")
        k = Kvl(base)
        res = lg.write_live_gates(k, "1", facts(), by="live-gates-write", cmd="live-gates-write", reason="why", apply=True, now=1700000000)
        self.assertEqual(len(k.guard.write.calls), 1)
        b, key, new, kw = k.guard.write.calls[0]
        self.assertEqual((b, key), ("BUCKET", "1"))
        self.assertEqual((kw["last"], kw["mode"], kw["by"], kw["cmd"], kw["reason"], kw["log_path"], kw["old"]), (7, "update", "live-gates-write", "live-gates-write", "why", "LOG", base))
        self.assertEqual({a: v for a, v in new.items() if a != "live_gates"}, base)
        self.assertEqual((new["live_gates"]["pr"], new["live_gates"]["head_sha"], new["live_gates"]["at"]), (12, HEAD, 1700000000))
        self.assertEqual(new["live_gates"]["gates"]["merge"], "pass")
        self.assertEqual((res["applied"], res["rev"]), (True, 8))

    def test_dry_never_calls_guard_write(self):
        k = Kvl(row())
        res = lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r")
        self.assertEqual(k.guard.write.calls, [])
        self.assertEqual((res["changed"], res["applied"]), (True, False))

    def test_apply_must_be_exactly_true(self):
        for v in ("true", 1, "yes"):
            k = Kvl(row())
            lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=v)
            self.assertEqual(k.guard.write.calls, [], v)

    def test_refused_and_no_row_never_write(self):
        ks = [Kvl(row()), Kvl(row(stage=7)), Kvl(None), Kvl(row(pr=99))]
        res = [lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True) for k in ks]
        self.assertEqual([len(k.guard.write.calls) for k in ks], [1, 0, 0, 0])
        self.assertTrue(all(r["refused"] and not r["applied"] for r in res[1:]))

    def test_a_second_apply_with_the_same_facts_writes_nothing_even_when_at_moved(self):
        k = Kvl(row())
        lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True, now=1700000000)
        res = lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True, now=1700000599)
        self.assertEqual((len(k.guard.write.calls), res["changed"]), (1, False))
        res = lg.write_live_gates(k, "1", facts(merge_state="DIRTY"), by="b", cmd="c", reason="r", apply=True, now=1700000600)
        self.assertEqual((len(k.guard.write.calls), res["changed"]), (2, True))

    def test_unchanged_facts_refresh_at_once_it_is_ten_minutes_old(self):
        # CHANGED (rule changed: the feed shows gates only while at is under 1800 s old, so a quiet PR needs its at renewed): the old assert said 'unchanged facts never write, even at +999 s'; now: no write under 600 s, one write from 600 s, then quiet again
        k = Kvl(row())
        lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True, now=1700000000)
        lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True, now=1700000599)
        self.assertEqual(len(k.guard.write.calls), 1)
        res = lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True, now=1700000600)
        self.assertEqual((len(k.guard.write.calls), res["changed"], k.r["live_gates"]["at"]), (2, True, 1700000600))
        self.assertEqual(k.guard.write.calls[1][2]["live_gates"]["gates"], k.guard.write.calls[0][2]["live_gates"]["gates"])
        lg.write_live_gates(k, "1", facts(), by="b", cmd="c", reason="r", apply=True, now=1700000700)
        self.assertEqual(len(k.guard.write.calls), 2)


class Cli(unittest.TestCase):
    def run_main(self, argv, kvl=None, opener=None):
        saved = kv_ledger.cli_open
        kv_ledger.cli_open = opener or (lambda by: kvl)
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = live_gates_write.main(argv)
        finally:
            kv_ledger.cli_open = saved
        return rc, out.getvalue(), err.getvalue()

    def facts_file(self, d):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(d, f)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_no_kv_is_a_usage_error(self):
        rc, _, _ = self.run_main(["--facts", "x"], opener=lambda by: self.fail("opened"))
        self.assertEqual(rc, 2)

    def test_db_refused_nothing_opened(self):
        rc, _, err = self.run_main(["--kv", "--db", "x", "--facts", "x"], opener=lambda by: self.fail("opened"))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", err)

    def test_facts_file_missing_or_not_an_object_is_not_checked(self):
        for arg in ([], ["--facts", "/nonexistent/x.json"], ["--facts", self.facts_file([1])]):
            rc, _, err = self.run_main(["--kv"] + arg, opener=lambda by: self.fail("opened"))
            self.assertEqual(rc, 2, arg)

    def test_not_checked_open_exits_2_and_name(self):
        seen = []
        rc, _, _ = self.run_main(["--kv", "--facts", self.facts_file({})], opener=lambda by: seen.append(by))
        self.assertEqual((rc, seen), (2, ["live-gates-write"]))

    def test_dry_then_apply_then_unchanged(self):
        k = Kvl(row())
        f = self.facts_file({"1": facts()})
        rc, out, _ = self.run_main(["--kv", "--facts", f], kvl=k)
        self.assertEqual(rc, 0)
        self.assertIn("1: would write live_gates ci_scan=pass pointmap=pass ci=pass read=pass merge=pass argos=pass", out)
        self.assertEqual(k.guard.write.calls, [])
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", f], kvl=k)
        self.assertEqual((rc, len(k.guard.write.calls)), (0, 2))
        self.assertIn("gate_results written", out)      # #2121: the tick also leaves the gate results, as a second guarded write
        self.assertIn("1: written (rev 8)", out)
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", f], kvl=k)
        self.assertEqual((rc, len(k.guard.write.calls)), (0, 2))
        self.assertIn("1: no change", out)

    def test_pr_mismatch_and_stage_outside_are_refused_exit_1_nothing_written(self):
        k = Kvl(row())
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": facts(pr=13)})], kvl=k)
        self.assertEqual(rc, 1)
        self.assertIn("1: REFUSED", out)
        self.assertEqual(k.guard.write.calls, [])
        k = Kvl(row(stage=7))
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": facts()})], kvl=k)
        self.assertEqual(rc, 1)
        self.assertIn("1: REFUSED", out)
        self.assertEqual(k.guard.write.calls, [])

    def test_no_row_and_row_without_pr_are_not_checked_exit_2(self):
        for k in (Kvl(None), Kvl(row(pr=None))):
            rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": facts()})], kvl=k)
            self.assertEqual(rc, 2)
            self.assertIn("1: NOT CHECKED", out)
            self.assertEqual(k.guard.write.calls, [])

    def test_a_failed_write_is_not_checked_for_that_ticket_only(self):
        k = Kvl(row())

        async def boom(*a, **kw):
            raise RuntimeError("wrong last sequence")
        k.guard.write = boom
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": facts()})], kvl=k)
        self.assertEqual(rc, 2)
        self.assertIn("1: NOT CHECKED", out)

    def test_a_guard_refusal_is_refused_exit_1(self):
        class DirectWriteRefused(Exception):
            pass
        k = Kvl(row())

        async def no(*a, **kw):
            raise DirectWriteRefused("no")
        k.guard.write = no
        rc, out, _ = self.run_main(["--kv", "--apply", "--facts", self.facts_file({"1": facts()})], kvl=k)
        self.assertEqual(rc, 1)
        self.assertIn("1: REFUSED", out)


if __name__ == "__main__":
    unittest.main()
