"""Row 2350 (copy of 2346): tools/build_progress_tick.py --kv --apply refused ONLY by the 3-clean-dry-runs gate prints the REFUSED line, runs the DRY pass (nothing written), logs one {mode: dry} line with the dry pass's own rc, and exits 2.
Every other refusal is unchanged. Fakes only (the rig of row 2342)."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_defect_2342_build_progress_gate as g  # noqa: E402
FakeKV, NOW, REFUSED_GATE, ROWS = g.FakeKV, g.NOW, g.REFUSED_GATE, g.ROWS

APPLY = ["--apply", "--switch"]


class Counting:
    def __init__(self):
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return ROWS, []


class RefusedApplyDry(unittest.TestCase):
    setUp, seed, dry, log = g.Gate.setUp, g.Gate.seed, g.Gate.dry, g.Gate.log      # the rig of row 2342, not its tests

    def go(self, extra=None, rows=None):
        reader = Counting()
        self.reader = reader
        argv = ["--results", self.results, "--kv", "--runlog", self.runlog, "--bundle-dir", os.path.join(self.dir, "state"), "--apply", "--switch", self.switch] + (extra or [])
        from build_progress_tick import main
        return main(argv, reader=reader, out=self.lines.append, clock=lambda: NOW, runner=lambda a: self.bundles.append(a) or 0, kv_open=FakeKV)

    def test_a_refused_apply_runs_the_dry_path_and_logs_one_dry_line(self):      # AP1
        self.seed([])
        rc = self.go()
        self.assertEqual(rc, 2, self.lines)
        self.assertTrue(any(REFUSED_GATE in x for x in self.lines), self.lines)
        self.assertEqual(self.reader.reads, 1, self.lines)
        log = self.log()
        self.assertEqual([(e["mode"], e["rc"]) for e in log], [("dry", 0)], log)

    def test_the_gate_fills_by_itself_after_three_clean_refused_applies(self):      # AP2
        self.seed([])
        for _ in range(3):
            self.assertEqual(self.go(), 2, self.lines)
        self.assertEqual([e["mode"] for e in self.log()], ["dry"] * 3)
        self.lines.clear()
        FakeKV.moves = []
        rc = self.go()
        self.assertFalse(any(REFUSED_GATE in x for x in self.lines), self.lines)
        self.assertEqual(self.log()[-1]["mode"], "apply", self.log())
        self.assertTrue(FakeKV.moves, (FakeKV.moves, self.lines))

    def test_a_refused_apply_dry_pass_writes_nothing(self):      # AP3
        self.seed([])
        self.go()
        self.assertEqual((FakeKV.moves, self.bundles), ([], []), self.lines)
        self.assertEqual({e["mode"] for e in self.log()}, {"dry"})
        self.assertFalse(os.path.isdir(os.path.join(self.dir, "state")) and os.listdir(os.path.join(self.dir, "state")), "no bundle or once file")

    def test_a_refused_apply_with_a_bad_dry_pass_does_not_open_the_gate(self):      # AP4
        self.seed([])
        os.remove(self.results)      # an unreadable results file: the dry pass is NOT CHECKED
        for _ in range(3):
            self.assertEqual(self.go(), 2, self.lines)
        log = self.log()
        self.assertEqual([(e["mode"], e["rc"]) for e in log], [("dry", 2)] * 3, log)
        self.lines.clear()
        self.go()
        self.assertTrue(any(REFUSED_GATE in x for x in self.lines), self.lines)

    def test_the_other_refusals_run_nothing_and_log_as_today(self):      # AP5 (pin)
        from build_progress_tick import main
        base = ["--results", self.results, "--kv", "--apply"]
        T = NOW
        for name, argv in (("no switch", base + ["--runlog", self.runlog, "--bundle-dir", os.path.join(self.dir, "s"), "--switch", os.path.join(self.dir, "none")]),
                           ("no runlog", base + ["--bundle-dir", os.path.join(self.dir, "s"), "--switch", self.switch]),
                           ("bad bundle", base + ["--runlog", self.runlog, "--bundle-dir", "/proc/nope/x", "--switch", self.switch])):
            self.lines.clear()
            self.seed([self.dry(1), self.dry(2), self.dry(3)])      # a clean gate for each case: only the named refusal stops the run
            reader = Counting()
            rc = main(argv, reader=reader, out=self.lines.append, clock=lambda: T, runner=lambda a: 0, kv_open=FakeKV)
            self.assertEqual((rc, reader.reads, FakeKV.moves), (2, 0, []), (name, self.lines))
        self.assertEqual([(e["mode"], e["rc"]) for e in self.log()[3:]], [("apply", 2)])      # the last case ("bad bundle") logs apply rc 2 as today; "no runlog" has no log to write to


if __name__ == "__main__":
    unittest.main()
