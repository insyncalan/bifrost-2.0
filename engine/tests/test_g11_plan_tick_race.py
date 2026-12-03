"""Row 2046 (G11) hostile-review fixes: one read of the plan file, an 'apply started' log line before the first write, an anchored plan tag, and pins for survivors. Helpers are in test_g11_plan_tick.py."""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, CLEAN, REFUSED_APPLY, hint, ledger, row, tool  # noqa: E402

ROWS = {"10": row(1), "20": row(0)}
PLAN = {"10": hint(), "20": hint()}
OTHER = "b" * 64


def failing_append(fail):
    """append_log that fails for the entries where fail(entry) is true"""
    real = tool().append_log
    return lambda p, e: False if fail(e) else real(p, e)


class OneRead(Base):
    def test_plan_swapped_after_the_gate_writes_only_what_was_hashed(self):
        real, calls = tool().clean_dry_runs, []

        def swap(*a, **k):
            r = real(*a, **k)
            calls.append(r)
            if len(calls) == 2:      # the check under the lock
                self.put_plan({"10": hint(), "20": hint(["10"])})
            return r
        self.put_log([CLEAN] * 3)
        with mock.patch.object(tool(), "clean_dry_runs", swap):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(len(calls), 2)
        for c in g.calls:      # either refused, or exactly the plan that was hashed
            self.assertEqual(c["new"]["depends_on"], [], out)


class ApplyStarted(Base):
    def test_started_line_is_logged_before_the_first_write(self):
        self.put_log([CLEAN] * 3)
        kv = ledger(ROWS)
        seen, real = [], tool().append_log

        def spy(p, e):
            seen.append((e["mode"], e["rc"], len(kv[1].calls)))
            return real(p, e)
        with mock.patch.object(tool(), "append_log", spy):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True, kv=kv)
        self.assertEqual(code, 0, out)
        self.assertEqual(seen[0], ("apply", 2, 0))      # rc 2, no write yet
        self.assertEqual(seen[-1], ("apply", 0, 2))

    def test_started_line_that_cannot_be_written_stops_with_no_write(self):
        self.put_log([CLEAN] * 3)
        with mock.patch.object(tool(), "append_log", failing_append(lambda e: e["mode"] == "apply")):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(g.calls, [])
        self.assertTrue(any(x.startswith("NOT CHECKED: run log") for x in out), out)

    def test_failed_final_log_line_exit_2_and_a_second_apply_is_refused(self):
        self.put_log([CLEAN] * 3)
        with mock.patch.object(tool(), "append_log", failing_append(lambda e: e["mode"] == "apply" and e["rc"] == 0)):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(len(g.calls), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log") for x in out), out)
        code, out, g2, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual((code, out, g2.calls), (2, [REFUSED_APPLY], []))


class PlanTag(Base):
    def clean(self, summary):
        self.put_log([json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": summary})] * 3)
        return tool().clean_dry_runs(self.log_path(), "a" * 64)

    def test_a_tag_must_end_the_summary_and_follow_a_space(self):
        self.assertFalse(self.clean("x plan=" + OTHER))      # a real tag of another plan
        self.assertTrue(self.clean("x plan=%s tail" % OTHER))      # not a tag: legacy line
        self.assertTrue(self.clean("xplan=" + OTHER))
        self.assertTrue(self.clean("x plan=%s\n" % OTHER))      # $ would match before a final newline


class Pins(Base):
    def test_dangling_symlink_stop_file_stops_the_run(self):
        os.symlink(os.path.join(self.dir, "nowhere"), self.stop_path())
        code, out, g, b = self.run_tool(ROWS, PLAN)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.log_entries()[-1]["mode"], "stopped")

    def test_dry_run_crash_logs_rc_2(self):
        with mock.patch.object(tool(), "run", side_effect=RuntimeError("x")):
            code, out, g, b = self.run_tool(ROWS, PLAN)
        self.assertEqual(code, 2)
        e = self.log_entries()[-1]
        self.assertEqual((e["mode"], e["rc"]), ("dry", 2))

    def test_plan_of_max_plus_one_bytes_is_refused(self):
        with open(self.plan, "wb") as f:
            f.write(b" " * (tool().MAX_PLAN + 1))
        code, out, g, b = self.run_tool(ROWS, None)
        self.assertEqual(code, 2)
        self.assertTrue(out[0].startswith("REFUSED: plan file is over"), out)

    def test_same_file_spelled_two_ways_lands_in_two_groups(self):
        self.put_log([CLEAN] * 3)
        code, out, g, b = self.run_tool(ROWS, {"10": hint(files=["./a"]), "20": hint(files=["a"])}, apply=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(c["new"]["parallel_group"] for c in g.calls), [1, 2])


if __name__ == "__main__":
    unittest.main()
