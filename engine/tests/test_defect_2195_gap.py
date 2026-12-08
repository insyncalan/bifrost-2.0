"""Row 2195 gap (Romanoff done-check NOT-COMPLETE on #1144): AP3 `since` and `hour` of a stop. A stop whose `since` is in the future, or whose hour is more than the time since `since` allows (hour*3600 > now - since + 3600), is NOT CHECKED for that ticket: no BUILD_STOPPED, no bundle, no move. A good stop still says "would write". Fake clock, tmp dirs, no network."""
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "bifrost" / ".."))
sys.path.insert(0, str(HERE.parents[1] / "tools"))
import build_progress_tick as bpt  # noqa: E402
import test_g11_v1_n3b_build_stop as n3b  # noqa: E402


class StopWindow(unittest.TestCase):
    def run_tick(self, hour, since):
        class B(n3b.Base):
            def runTest(self):
                pass
        b = B()
        b.setUp()
        self.addCleanup(b.tearDown)
        res = b.results({"10": n3b.entry(hour=hour, since=since)})
        lines = []
        rc = bpt.main(["--results", res, "--bundle-dir", os.path.join(b.dir, "bundles")], reader=lambda: ({"10": n3b.ROWS["10"]}, []), out=lines.append, clock=lambda: n3b.NOW)
        return rc, lines

    def test_a_since_in_the_future_is_not_checked_and_nothing_is_planned(self):
        for since in (n3b.NOW + 1, n3b.NOW + 86400):
            rc, lines = self.run_tick(5, since)
            self.assertEqual(rc, 2, (since, lines))
            self.assertTrue(any(x.startswith("ticket 10 NOT CHECKED") and "future" in x for x in lines), lines)
            self.assertFalse(any("would write" in x or "would bundle" in x or "would move" in x for x in lines), lines)

    def test_an_hour_beyond_the_time_since_is_not_checked_and_nothing_is_planned(self):
        for since in (n3b.NOW - 3600, n3b.NOW - 3 * 3600):      # hour 5 needs about 4 hours or more since `since`
            rc, lines = self.run_tick(5, since)
            self.assertEqual(rc, 2, (since, lines))
            self.assertTrue(any(x.startswith("ticket 10 NOT CHECKED") and "build hour" in x for x in lines), lines)
            self.assertFalse(any("would write" in x for x in lines), lines)

    def test_a_stop_inside_the_window_is_still_planned(self):
        for since in (n3b.NOW - 5 * 3600, n3b.NOW - 4 * 3600 - 1, n3b.NOW - 10 * 3600):      # exactly the hour, one hour of slack, long ago
            rc, lines = self.run_tick(5, since)
            self.assertEqual(rc, 0, (since, lines))
            self.assertIn("would write: ticket 10 BUILD_STOPPED hour 5", lines)


if __name__ == "__main__":
    unittest.main()
