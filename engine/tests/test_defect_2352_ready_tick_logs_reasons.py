"""Row 2352: tools/ready_tick_run.py prints the child's NOT CHECKED / REFUSED lines (and its `not_checked: <row> <why>` lines) after the summary and keeps them in the run log line as the new field `reasons` (at most 5 entries of at most 200 characters, control characters escaped).
The gate, the exit code and the four old log fields do not change. Fakes only (the rig of row 1912)."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_ready_tick_run as g  # noqa: E402

NC = "NOT CHECKED: ticket 7 has no card on the board items file (no move)"
SUM = g.SUMMARY.replace("not_checked=0", "not_checked=1")


class Reasons(g.Base):
    def go(self, text, rc=2, args=()):
        self.out.clear()
        return self.run_it(list(args), runner=g.FakeRunner(rc=rc, text=text))

    def test_a_not_checked_line_of_the_child_is_printed_after_the_summary(self):      # AP1
        rc, _ = self.go(NC + "\n" + SUM)
        i = next(k for k, x in enumerate(self.out) if x.startswith("ready-tick-run "))
        self.assertEqual(self.out[i + 1:], [NC], self.out)
        self.assertEqual(rc, 2)

    def test_the_run_log_line_carries_the_reasons(self):      # AP2
        self.go("not_checked: 7 the move was not made\n" + NC + "\n" + SUM)
        e = self.log_lines()[-1]
        self.assertEqual(e["reasons"], ["not_checked: 7 the move was not made", NC], e)
        self.assertEqual(sorted(k for k in e if k != "reasons"), ["mode", "rc", "summary", "ts"])
        self.assertEqual((e["mode"], e["rc"], e["summary"]), ("dry", 2, SUM))

    def test_the_reasons_are_bounded_and_escaped(self):      # AP3
        lines = ["NOT CHECKED: ticket %d: %s" % (i, "x" * 300) for i in range(8)]
        self.go("\n".join(lines) + "\nNOT CHECKED: bell \x07 and esc \x1b[31m red\n" + SUM)
        e = self.log_lines()[-1]["reasons"]
        self.assertLessEqual(len(e), 5, e)
        self.assertTrue(all(len(x) <= 200 for x in e), [len(x) for x in e])
        self.assertTrue(e[-1].startswith("+") and e[-1].endswith(" more"), e)
        printed = [x for x in self.out if not x.startswith("ready-tick-run ")]
        self.assertEqual(printed, e)
        self.go("NOT CHECKED: bell \x07 and esc \x1b[31m red\n" + SUM)
        r = self.log_lines()[-1]["reasons"]
        self.assertEqual(len(r), 1)
        self.assertFalse(any(ord(c) < 32 or ord(c) == 127 for x in r + self.out for c in x), (r, self.out))

    def test_a_dry_run_keeps_not_checked_and_refused_lines(self):      # AP4
        self.go(NC + "\nREFUSED: --kv needs a ledger\n" + SUM)
        self.assertEqual(self.log_lines()[-1]["reasons"], [NC, "REFUSED: --kv needs a ledger"])
        self.assertEqual(self.log_lines()[-1]["mode"], "dry")

    def test_the_gate_and_the_exit_code_are_unchanged(self):      # AP5 (pin)
        rc, _ = self.go(g.SUMMARY, rc=0)
        self.assertEqual(rc, 0)
        self.assertNotIn("reasons", self.log_lines()[-1])      # a clean run adds nothing to the line
        self.seed(self.clean())
        rc, _ = self.go(NC + "\n" + SUM, rc=2, args=("--apply", "--requester", "jarvis"))
        self.assertEqual(rc, 2)
        withr = [dict(x, reasons=["NOT CHECKED: a"]) for x in self.clean()]
        self.seed(withr)      # the gate answers the same for lines with and without reasons
        rc, r = self.go(g.SUMMARY, rc=0, args=("--apply", "--requester", "jarvis"))
        self.assertEqual((rc, "--apply" in r.calls[0]), (0, True))
        self.seed(self.clean(2))
        rc, r = self.go(g.SUMMARY, rc=0, args=("--apply", "--requester", "jarvis"))
        self.assertEqual((rc, "--apply" in r.calls[0]), (2, False))


if __name__ == "__main__":
    unittest.main()
