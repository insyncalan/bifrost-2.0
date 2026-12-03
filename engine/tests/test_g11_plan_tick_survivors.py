"""Row 2046 (G11): pins for tools/plan_tick.py lines that no other test fixes: same-file groups, path
normalising, ticket number order, a row that vanishes before its write, a row that is not an object,
the busy lock, a dependency with no row, a self dependency, a dependency on a later-stage row.
Helpers are in test_g11_plan_tick.py (imported, not copied)."""
import fcntl
import os
import signal
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, CLEAN, SUMMARY, hint, ledger, row  # noqa: E402


class Apply(Base):
    def applied(self, rows, plan):
        code, out, g, b = self.run_apply(rows, plan)
        self.assertEqual(code, 0, out)
        return self.written(g)

    def groups(self, rows, plan):
        return {t: r["parallel_group"] for t, r in self.applied(rows, plan).items()}


class SameFile(Apply):
    def test_two_free_tickets_naming_one_file_get_different_groups(self):
        g = self.groups({"1": row(0), "2": row(0)}, {"1": hint(files=["a.py"]), "2": hint(files=["a.py"])})
        self.assertEqual(g, {"1": 1, "2": 2})

    def test_paths_are_compared_after_normalising(self):
        for x, y in (("./a.py", "a.py"), ("x//y", "x/y"), ("d/", "d")):
            self.setUp()
            g = self.groups({"1": row(0), "2": row(0)}, {"1": hint(files=[x]), "2": hint(files=[y])})
            self.assertEqual(g, {"1": 1, "2": 2}, (x, y))


class Order(Apply):
    def test_ticket_9_ranks_before_ticket_10(self):
        w = self.applied({"9": row(1, "P1"), "10": row(1, "P1")}, {"9": hint(), "10": hint()})
        self.assertEqual((w["9"]["rank"], w["10"]["rank"]), (0, 1))


class Lines(Apply):
    def test_a_row_gone_before_its_write_names_valueerror(self):
        self.put_log([CLEAN] * 3)
        k, g, b = ledger({"10": row(1)})
        with mock.patch.object(k, "get", return_value=None):
            code, out, g, b = self.run_tool(None, {"10": hint()}, apply=True, kv=(k, g, b))
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 10: not written (ValueError)")
        self.assertEqual(g.calls, [])

    def test_a_row_that_is_not_an_object(self):
        code, out, g, b = self.run_tool({"7": "x", "10": row(1)}, {"10": hint()})
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 7: row is not an object")
        self.assertEqual(len(out), 2, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "1", "0", "1"))

    def test_dependency_on_a_ticket_with_no_row(self):
        code, out, g, b = self.run_tool({"5": row(1)}, {"5": hint(deps=["999"])})
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 5: depends on ticket 999, which has no row or is not planned")

    def test_self_dependency_is_not_a_cycle(self):
        code, out, g, b = self.run_tool({"5": row(1)}, {"5": hint(deps=["5"])})
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 5: a ticket cannot depend on itself")
        self.assertEqual(len(out), 2, out)

    def test_stage_1_ticket_may_depend_on_a_later_stage_row(self):
        w = self.applied({"3": row(1), "7": row(2)}, {"3": hint(deps=["7"])})
        self.assertEqual(sorted(w), ["3"])
        self.assertEqual((w["3"]["parallel_group"], w["3"]["depends_on"]), (1, ["7"]))


class BusyLock(Base):
    def test_a_held_lock_gives_busy_and_no_write_without_blocking(self):
        self.put_log([CLEAN] * 3)
        fd = os.open(os.path.join(self.sd, "plan-tick.lock"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)

        def late(*a):
            raise AssertionError("blocked on the lock")
        old = signal.signal(signal.SIGALRM, late)
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        signal.alarm(5)
        try:
            code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()}, apply=True)
        finally:
            signal.alarm(0)
        self.assertEqual(code, 0, out)
        self.assertIn("plan-tick busy", out[-1])
        self.assertEqual((g.calls, b.updates, len(self.log_entries())), ([], [], 3))


if __name__ == "__main__":
    unittest.main()
