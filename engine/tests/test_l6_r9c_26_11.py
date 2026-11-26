"""Lang W1 item 6 (B4), 26-11. R9c after ALAN 25-11 14:31, as relayed (Jarvis WO-M21175, in Cap's notes
/home/creaite/dev.env/comms/cap-bifrost2-read-1692807-findings-25-11.md:181): "7 R9c clock = sweep that first reads the evidence".
Alan's own words are not on this box: only that relay and Cap's break note ("R9c sweep reads evidence first").
Lang's probe (sweeps every half hour, logs collected by the sweep, a push at 3 h so that the 6 h sweep keeps the build):
a push told at 6.5 h and dated 6.5 h gives STAGE_RETURN at 12.5 h; told at 6.5 h and dated 1000 h gives BUILD_STAYS at 10.0 h and STAGE_RETURN at 16.0 h.
READING of the words used here (the expected values rest on it): the sweep that first reads the evidence is the first sweep that runs after the
evidence was told; evidence dated past that sweep is counted at that sweep's time, so it gives the same decisions as evidence dated at that sweep."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_clocks_r9_r10_25_11 import B, DECIDED  # noqa: E402

TOLD = {0.5: 6.5, 1.0: 7.0}      # the step of the sweeps -> the first sweep after the push told at 6.5 h


def run(step, dated, end=30):
    """Sweeps every `step` h from `step` to `end`; a push at 3 h; at 6.5 h, before any sweep of that time, a push dated `dated` h."""
    t, h = B(("push", 3)), step
    while h <= end + 1e-9:
        if abs(h - TOLD[step]) < 1e-9:
            t.add(("push", dated))
        t.hour(h)
        h = round(h + step, 6)
    return t, t.when("BUILD_LOG", *DECIDED)


class ProbeOfLang(unittest.TestCase):
    def test_control_told_and_dated_at_6_5_h_returns_at_12_5_h(self):
        t, got = run(0.5, 6.5)
        self.assertEqual(got, [("BUILD_LOG", 2), ("BUILD_LOG", 5), ("BUILD_STAYS", 6), ("BUILD_LOG", 6), ("BUILD_LOG", 8.5), ("BUILD_LOG", 11.5), ("STAGE_RETURN", 12.5)])
        self.assertTrue(t.rebuilt_equal())

    def test_told_at_6_5_h_dated_1000_h_is_counted_at_the_6_5_h_sweep(self):
        t, got = run(0.5, 1000)
        self.assertEqual(got, run(0.5, 6.5)[1])
        self.assertTrue(t.rebuilt_equal())

    def test_told_at_6_5_h_dated_1000_h_no_second_stay_at_10_h_no_return_at_16_h(self):
        _, got = run(0.5, 1000)
        self.assertNotIn(("BUILD_STAYS", 10.0), got)
        self.assertNotIn(("STAGE_RETURN", 16.0), got)
        self.assertIn(("STAGE_RETURN", 12.5), got)

    def test_hourly_sweeps_told_at_6_5_h_dated_1000_h_counted_at_the_7_h_sweep(self):
        _, control = run(1.0, 7.0)
        t, got = run(1.0, 1000)
        self.assertEqual(got, control)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
