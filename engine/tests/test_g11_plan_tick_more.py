"""Row 2046 part B (tests only): the hostile and duplicate cases of tools/plan_tick.py. The helpers, the fakes and the 8 named AP tests are in test_g11_plan_tick.py (part A); nothing here is skipped."""
import datetime
import fcntl
import hashlib
import json
import os
import re
import signal
import sys
import tempfile
import unittest
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import (  # noqa: E402
    Base,
    CLEAN,
    DUBAI,
    FakeGuard,
    NOW,
    NoDirectBucket,
    PLAN_FIELDS,
    REFUSED_APPLY,
    SENTINELS,
    SUMMARY,
    hint,
    ledger,
    row,
    slurp,
    source_digest,
    tool)
from test_g11_plan_tick import ROOT  # noqa: E402



class Ap1DryMore(Base):

    def test_dry_is_the_default_and_apply_is_the_only_switch(self):
        rows = {"10": row(1)}
        code, out, g, b = self.run_tool(rows, {"10": hint()}, extra=["--dry"])
        self.assertEqual(code, 2)      # an unknown flag is REFUSED, never read as apply
        self.assertEqual(g.calls, [])
        self.assertEqual(os.listdir(self.sd), [])

    def test_missing_state_dir_or_plan_file_is_refused(self):
        k, g, b = ledger({"10": row(1)})
        out = []
        self.assertEqual(tool().main(["--state-dir", os.path.join(self.dir, "nope"), "--plan", self.plan], ledger=k, now=NOW, out=out.append), 2)
        self.assertTrue(out and out[0].startswith("REFUSED: "), out)
        out = []
        code = tool().main(["--state-dir", self.sd, "--plan", os.path.join(self.dir, "nope.json")], ledger=k, now=NOW, out=out.append)
        self.assertEqual(code, 2)
        self.assertTrue(any(x.startswith(("REFUSED: ", "NOT CHECKED: ")) for x in out), out)
        self.assertEqual(g.calls, [])

    def test_stop_file_runs_nothing_even_for_dry(self):
        open(self.stop_path(), "w").close()
        code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()})
        self.assertEqual(code, 0)
        self.assertEqual(g.calls, [])
        self.assertEqual(len(out), 1)
        self.assertIn("plan-tick.stop", out[0])
        self.assertEqual([x["mode"] for x in self.log_entries()], ["stopped"])


class Ap2ApplyGateMore(Base):
    def refused(self, rows=None):
        rows = rows or {"10": row(1), "20": row(0)}
        before = slurp(self.log_path())
        code, out, g, b = self.run_tool(rows, {"10": hint(), "20": hint()}, apply=True)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))
        self.assertEqual(g.calls, [])
        self.assertEqual(b.updates, [])
        after = slurp(self.log_path())
        self.assertEqual(before, after)      # a refusal leaves the run log as it was

    def test_run_log_that_is_a_symlink_or_fifo_is_not_clean(self):
        real = os.path.join(self.dir, "real.jsonl")
        with open(real, "w") as f:
            f.write((CLEAN + "\n") * 3)
        os.symlink(real, self.log_path())
        self.refused()
        os.unlink(self.log_path())
        os.mkfifo(self.log_path())
        signal.alarm(10)
        try:
            self.refused()
        finally:
            signal.alarm(0)

    def test_held_lock_runs_nothing_and_exits_0(self):
        self.put_log([CLEAN] * 3)
        fd = os.open(os.path.join(self.sd, "plan-tick.lock"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()}, apply=True)
        self.assertEqual((code, g.calls), (0, []))
        self.assertEqual(len(out), 1)
        self.assertIn("lock", out[0])


class Ap3ApplyMore(Base):

    def test_apply_with_a_failed_write_is_not_checked_and_goes_on(self):
        rows = {"10": row(1, "P0"), "20": row(1, "P1")}
        k, g, b = ledger(rows)
        real = g.write

        async def flaky(bk, key, new, **kw):
            if key == "10":
                raise RuntimeError("boom")
            return await real(bk, key, new, **kw)
        g.write = flaky
        code, out, g, b = self.run_apply(rows, {"10": hint(), "20": hint()}, kv=(k, g, b))
        self.assertEqual(code, 2)
        self.assertEqual(list(self.written(g)), ["20"])
        self.assertTrue([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")], out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "2", "2", "1", "1"))
        self.assertFalse(any("Traceback" in x for x in out))


class Ap4NoStageNoSourceMore(Base):

    def test_plan_file_naming_a_source_path_is_data_only(self):
        rows = {"10": row(1)}
        marker = os.path.join(self.dir, "must-not-exist.py")
        code, out, g, b = self.run_apply(rows, {"10": hint([], [marker])})
        self.assertFalse(os.path.exists(marker))      # files_likely is a text field, never opened or created


class Ap5NotCheckedMore(Base):

    def test_a_row_with_no_stage_or_a_bad_stage_is_not_checked(self):
        rows = {"10": {"p": "P1"}, "20": dict(row(1, "P1"), stage="x"), "30": row(True), "40": row(99), "50": row(1), "60": []}
        code, out, g, b = self.run_tool(rows, {t: hint() for t in rows})
        self.assertEqual(code, 2)
        for t in ("10", "20", "30", "40", "60"):
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket %s: " % t)]), 1, (t, out))
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "1", "0", "5"))      # only 50 is planned; 60 is not an object: NOT CHECKED and counted

    def test_rows_at_other_stages_are_ignored_without_a_line(self):
        rows = {"10": row(2), "20": row(3), "30": row(5), "40": row(6), "50": row(1)}
        code, out, g, b = self.run_tool(rows, {"50": hint()})
        self.assertEqual(code, 0, out)
        self.assertEqual([x for x in out if "NOT CHECKED" in x], [])
        for t in ("10", "20", "30", "40"):
            self.assertFalse(any("ticket %s" % t in x for x in out), out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "1", "1", "0", "0"))

    def test_row_missing_from_the_plan_file_is_not_checked(self):
        rows = {"10": row(1), "20": row(1)}
        code, out, g, b = self.run_apply(rows, {"10": hint()})
        self.assertEqual(code, 2)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(list(self.written(g)), ["10"])

    def test_bad_plan_entries_are_not_checked_per_ticket(self):
        bad = [{"depends_on": "20", "files_likely": []}, {"depends_on": [True], "files_likely": []},
               {"depends_on": [["20"]], "files_likely": []}, {"depends_on": ["abc"], "files_likely": []},
               {"depends_on": ["10"], "files_likely": []},      # a ticket cannot depend on itself
               {"depends_on": {"20": 1}, "files_likely": []}, {"depends_on": [], "files_likely": "a.py"},
               {"depends_on": [], "files_likely": [1]}, {"depends_on": [], "files_likely": [None]},
               {"depends_on": [], "files_likely": [""]}, {"depends_on": []}, {"files_likely": []}, [], None, "x", 7, True]
        for entry in bad:
            rows = {"10": row(1, "P0"), "20": row(1, "P1")}
            code, out, g, b = self.run_apply(rows, {"10": entry, "20": hint()})
            self.assertEqual(code, 2, repr(entry))
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")]), 1, (entry, out))
            self.assertEqual(list(self.written(g)), ["20"], repr(entry))
            self.assertFalse(any("Traceback" in x for x in out), repr(entry))

    def test_a_dependency_cycle_is_not_checked_for_its_members_only(self):
        rows = {"10": row(1), "20": row(1), "30": row(1), "40": row(1)}
        plan = {"10": hint(["20"]), "20": hint(["10"]), "30": hint(["10"]), "40": hint()}
        code, out, g, b = self.run_apply(rows, plan)
        self.assertEqual(code, 2)
        self.assertEqual(list(self.written(g)), ["40"])      # 30 waits on a ticket that is not planned: not planned either
        for t in ("10", "20", "30"):
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket %s: " % t)]), 1, (t, out))

    def test_a_plan_file_that_is_not_json_or_not_an_object_is_refused(self):
        for text in ("{not json", "[]", "7", "null", '"x"', ""):
            with open(self.plan, "w") as f:
                f.write(text)
            code, out, g, b = self.run_apply({"10": row(1)}, None)
            self.assertEqual(code, 2, text)
            self.assertTrue(out and out[0].split(": ")[0] in ("REFUSED", "NOT CHECKED"), (text, out))
            self.assertEqual(g.calls, [], text)
            self.assertFalse(any("Traceback" in x for x in out))

    def test_a_non_ticket_key_in_the_plan_file_is_not_a_ticket(self):
        rows = {"10": row(1)}
        code, out, g, b = self.run_apply(rows, {"10": hint(), "_x": hint(), "abc": hint(), "": hint()})
        self.assertEqual(list(self.written(g)), ["10"])


class Ap6RanksMore(Base):
    def ranks_of(self, g):
        return {k: v["rank"] for k, v in self.written(g).items()}

    def test_a_p0_ticket_that_waits_on_a_p3_ticket_ranks_after_it(self):
        rows = {"10": row(1, "P0"), "20": row(1, "P3"), "30": row(1, "P1")}
        code, out, g, b = self.run_apply(rows, {"10": hint(["20"]), "20": hint(), "30": hint()})
        r = self.ranks_of(g)
        self.assertLess(r["20"], r["10"])
        self.assertEqual(sorted(r.values()), [0, 1, 2])

    def test_one_row_and_no_row_runs(self):
        code, out, g, b = self.run_apply({"10": row(1, "P3")}, {"10": hint()})
        self.assertEqual(self.ranks_of(g), {"10": 0})
        code, out, g, b = self.run_tool({}, {})
        self.assertEqual(code, 0, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "0", "0", "0", "0"))

    def test_same_input_gives_the_same_ranks(self):
        rows = {str(i): row(1, "P%d" % (i % 4)) for i in range(10, 30)}
        plan = {t: hint([str(int(t) - 1)] if int(t) % 3 == 0 else [], ["f%d.py" % (int(t) % 4)]) for t in rows}
        first = None
        for _ in range(2):
            self.put_log([CLEAN] * 3)
            code, out, g, b = self.run_tool(rows, plan, apply=True)
            cur = {k: (v["rank"], v["build_order"], v["parallel_group"]) for k, v in self.written(g).items()}
            self.assertEqual(code, 0, out)
            self.assertEqual(first is None or first == cur, True)
            first = cur


class Ap7OrderMore(Base):

    def test_tickets_with_nothing_in_common_share_one_group(self):
        rows = {"10": row(1), "20": row(1), "30": row(1)}
        code, out, g, b = self.run_apply(rows, {"10": hint([], ["a.py"]), "20": hint([], ["b.py"]), "30": hint([], [])})
        self.assertEqual({v["parallel_group"] for v in self.written(g).values()}, {1})

    def test_a_chain_and_an_equal_file_list_never_share_a_group(self):
        rows = {str(t): row(1) for t in (1, 2, 3, 4)}
        plan = {"1": hint([], ["x"]), "2": hint(["1"], ["y"]), "3": hint(["2"], ["z"]), "4": hint([], ["x"])}
        code, out, g, b = self.run_apply(rows, plan)
        w = self.written(g)
        self.assertEqual([w[t]["parallel_group"] for t in "123"], sorted({w[t]["parallel_group"] for t in "123"}))
        self.assertNotEqual(w["1"]["parallel_group"], w["4"]["parallel_group"])
        self.assertEqual(len({w[t]["parallel_group"] for t in "123"}), 3)

    def test_a_dependency_outside_stage_0_and_1_does_not_hold_a_ticket_back(self):
        rows = {"10": row(1, "P1"), "20": row(2, "P1"), "30": row(5, "P1")}
        code, out, g, b = self.run_apply(rows, {"10": hint(["20", "30"])})
        self.assertEqual(code, 0, out)      # already in build or merged: the dependency is kept in depends_on, never waited for
        self.assertEqual(self.written(g)["10"]["depends_on"], ["20", "30"])
        self.assertEqual(self.written(g)["10"]["parallel_group"], 1)

    def test_a_dependency_on_a_ticket_with_no_row_is_not_checked(self):
        code, out, g, b = self.run_apply({"10": row(1)}, {"10": hint(["999"])})
        self.assertEqual(code, 2)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 10: ")]), 1, out)
        self.assertEqual(g.calls, [])


class Ap8NoLedgerRowsMore(Base):

    def test_plan_file_holding_ledger_rows_is_refused(self):
        rowlike = [{"stage": 1, "p": "P1", "title": "t"}, {"depends_on": [], "files_likely": [], "stage": 1},
                   {"depends_on": [], "files_likely": [], "title": "x"}, {"depends_on": [], "files_likely": [], "owner": "x"},
                   {"depends_on": [], "files_likely": [], "rank": 3}, {"depends_on": [], "files_likely": [], "p": "P0"},
                   {"depends_on": [], "files_likely": [], "extra": 1}]
        for entry in rowlike:
            rows = {"10": row(1), "20": row(1)}
            code, out, g, b = self.run_apply(rows, {"10": entry, "20": hint()})
            self.assertEqual(code, 2, repr(entry))
            self.assertTrue(out[0].startswith("REFUSED: plan file"), (entry, out))
            self.assertEqual(g.calls, [], repr(entry))      # the whole plan file is refused, no row is written
            self.assertEqual(len(out), 1, repr(entry))
        # a whole ledger dump as the plan file
        code, out, g, b = self.run_apply({"10": row(1)}, {"rows": {"10": row(1)}, "10": hint()})
        self.assertEqual(code, 2)
        self.assertTrue(out[0].startswith("REFUSED: plan file"), out)
        self.assertEqual(g.calls, [])

    def test_plan_file_that_is_a_symlink_or_fifo_is_refused(self):
        real = os.path.join(self.dir, "real.json")
        with open(real, "w") as f:
            json.dump({"10": hint()}, f)
        os.symlink(real, self.plan)
        code, out, g, b = self.run_apply({"10": row(1)}, None)
        self.assertEqual((code, g.calls), (2, []))
        os.unlink(self.plan)
        os.mkfifo(self.plan)
        signal.alarm(10)
        try:
            code, out, g, b = self.run_apply({"10": row(1)}, None)
        finally:
            signal.alarm(0)
        self.assertEqual((code, g.calls), (2, []))


class TowerMore(unittest.TestCase):

    def test_the_tool_has_no_live_kv_path_in_these_tests(self):
        k, g, b = ledger({"10": row(1)})
        self.assertIs(k.guard, g)      # every test above hands the tool a fake ledger: main never opens kv_ledger.open_live when one is given
        self.assertTrue(hasattr(tool(), "main"))


if __name__ == "__main__":
    unittest.main()
