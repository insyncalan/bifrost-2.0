"""Row 2046 (G11): pins for behaviour of tools/plan_tick.py that no other test fixes.
(a) the stop file and the streak are looked at again once the lock is held: a stop file that appears between the pre-lock gate and the lock stops the run before any write.
(b) --apply reads the plan file twice (the sha before the lock, the bytes under it); a dry run reads it once.
(c) exit 2 when the 'stopped' run log line cannot be written.
(d) a failed 'apply started' write: exit 2, no row written.
(e) a KeyboardInterrupt in the middle of the writes leaves the run log at 'apply started'.
Helpers are in test_g11_plan_tick.py (imported, not copied)."""
import fcntl
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, CLEAN, SUMMARY, REFUSED_APPLY, hint, ledger, row, tool  # noqa: E402

ROWS = {"10": row(1, "P0"), "20": row(1, "P1")}
PLAN = {"10": hint(), "20": hint()}


def stopped_line(sd):
    return "plan-tick stopped: %s is present, nothing run" % os.path.join(sd, "plan-tick.stop")


class StopUnderTheLock(Base):
    def read_hook(self, on_second):
        real, n = tool().read_plan, []

        def read(path):
            n.append(path)
            if len(n) == 2:      # the read under the lock: the pre-lock gate is long past
                on_second()
            return real(path)
        return mock.patch.object(tool(), "read_plan", read), n

    def test_stop_file_created_after_the_pre_lock_gate_stops_the_run_before_any_write(self):
        self.put_log([CLEAN] * 3)
        patch, reads = self.read_hook(lambda: open(self.stop_path(), "w").close())
        with patch:
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(len(reads), 2)
        self.assertEqual((code, out), (0, [stopped_line(self.sd)]))
        self.assertEqual((g.calls, b.updates), ([], []))
        e = self.log_entries()
        self.assertEqual(len(e), 4)      # the 3 clean lines and ONE stopped line: no 'apply started'
        self.assertEqual((e[-1]["mode"], e[-1]["rc"], e[-1]["summary"]), ("stopped", 0, stopped_line(self.sd)))

    def test_streak_broken_after_the_pre_lock_gate_refuses_the_run_before_any_write(self):
        self.put_log([CLEAN] * 3)
        patch, reads = self.read_hook(lambda: self.put_log([CLEAN] * 2))
        with patch:
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(len(reads), 2)
        self.assertEqual((code, out), (2, [REFUSED_APPLY]))
        self.assertEqual((g.calls, b.updates), ([], []))
        self.assertEqual(len(self.log_entries()), 2)      # a refusal logs nothing

    def test_without_a_change_the_same_two_reads_go_on_to_write(self):
        self.put_log([CLEAN] * 3)
        patch, reads = self.read_hook(lambda: None)
        with patch:
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual((code, len(reads), sorted(self.written(g))), (0, 2, ["10", "20"]), out)


class PlanReadCount(Base):
    def count(self, apply):
        real, n = tool().read_plan, []

        def read(path):
            n.append(path)
            return real(path)
        with mock.patch.object(tool(), "read_plan", read):
            code, out, g, b = self.run_apply(ROWS, PLAN) if apply else self.run_tool(ROWS, PLAN)
        self.assertEqual(code, 0, out)
        return len(n)

    def test_apply_reads_the_plan_twice(self):
        self.assertEqual(self.count(True), 2)

    def test_dry_run_reads_the_plan_once(self):
        self.assertEqual(self.count(False), 1)


class StoppedLineLost(Base):
    def lost_log(self):
        os.mkdir(self.log_path())      # the run log cannot be opened for append

    def test_dry_run_with_the_stop_file_and_an_unwritable_log_exits_2(self):
        self.lost_log()
        open(self.stop_path(), "w").close()
        code, out, g, b = self.run_tool(ROWS, PLAN)
        self.assertEqual(code, 2, out)
        self.assertEqual(out[0], stopped_line(self.sd))
        self.assertTrue(out[1].startswith("NOT CHECKED: run log ") and out[1].endswith(" not written"), out)
        self.assertEqual(len(out), 2)
        self.assertEqual((g.calls, b.updates), ([], []))

    def test_apply_with_the_stop_file_and_an_unwritable_log_exits_2(self):
        open(self.stop_path(), "w").close()
        self.lost_log()
        code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2, out)
        self.assertEqual(out[0], stopped_line(self.sd))
        self.assertTrue(out[1].startswith("NOT CHECKED: run log "), out)
        self.assertEqual((g.calls, b.updates), ([], []))

    def test_stop_file_under_the_lock_with_an_unwritable_log_exits_2(self):
        self.put_log([CLEAN] * 3)
        real, n = tool().append_log, []

        def append(path, entry):
            n.append(entry)
            return False if entry["mode"] == "stopped" else real(path, entry)
        rp, reads = tool().read_plan, []

        def read(path):
            reads.append(path)
            if len(reads) == 2:
                open(self.stop_path(), "w").close()
            return rp(path)
        with mock.patch.object(tool(), "append_log", append), mock.patch.object(tool(), "read_plan", read):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2, out)
        self.assertEqual([x["mode"] for x in n], ["stopped"])
        self.assertEqual((g.calls, b.updates), ([], []))

    def test_a_written_stopped_line_is_exit_0(self):
        open(self.stop_path(), "w").close()
        code, out, g, b = self.run_tool(ROWS, PLAN)
        self.assertEqual((code, out), (0, [stopped_line(self.sd)]))


class StartedLineLost(Base):
    def test_a_failed_apply_started_write_exits_2_and_writes_no_row(self):
        self.put_log([CLEAN] * 3)
        real, seen = tool().append_log, []

        def append(path, entry):
            seen.append(entry["summary"])
            return False if "apply started" in entry["summary"] else real(path, entry)
        with mock.patch.object(tool(), "append_log", append):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2, out)
        self.assertEqual(len(seen), 1)
        self.assertEqual(len(out), 1, out)
        self.assertTrue(out[0].startswith("NOT CHECKED: run log ") and out[0].endswith(" not written"), out)
        self.assertEqual((g.calls, b.updates), ([], []))
        self.assertEqual(len(self.log_entries()), 3)      # nothing was added
        for t, r in ROWS.items():
            self.assertEqual(b.row(t), r)


class InterruptMidWrite(Base):
    def test_keyboard_interrupt_in_the_second_write_leaves_the_log_at_apply_started(self):
        self.put_log([CLEAN] * 3)
        k, g, b = ledger(ROWS)
        real = g.write

        async def write(bk, key, new, **kw):
            if key == "20":
                raise KeyboardInterrupt()
            return await real(bk, key, new, **kw)
        g.write = write
        out = []
        argv = ["--state-dir", self.sd, "--plan", self.plan, "--apply"]
        self.put_plan(PLAN)
        import test_g11_plan_tick as base
        with self.assertRaises(KeyboardInterrupt):
            tool().main(argv, ledger=k, now=base.NOW, out=out.append)
        self.assertEqual([c["key"] for c in g.calls], ["10"])
        e = self.log_entries()
        self.assertEqual(len(e), 4)
        self.assertEqual((e[-1]["mode"], e[-1]["rc"]), ("apply", 2))
        self.assertIn("mode=apply started", e[-1]["summary"])
        self.assertFalse([x for x in out if SUMMARY.match(x)], out)      # no summary line
        fd = os.open(os.path.join(self.sd, "plan-tick.lock"), os.O_RDWR)      # the lock was let go
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # the streak is broken: the next apply is refused
        code, out2, g2, b2 = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual((code, out2), (2, [REFUSED_APPLY]))


if __name__ == "__main__":
    unittest.main()
