"""Row 2365: one NOT CHECKED row must not fail the whole run (Alan 17-12 ~01:05 "yes on row 2178"). Fake KV reader, temp files, no live anything."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_v1_build_progress_cron import ROWS, build_progress_tick, entry  # noqa: E402


class Defect2365(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.lines = []

    def results(self, obj):
        p = os.path.join(self.dir, "results.json")
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def run_main(self, obj, rows=ROWS, nc=()):
        self.lines.clear()
        return build_progress_tick.main(["--results", self.results(obj)], reader=lambda: (rows, list(nc)), out=self.lines.append)

    def test_one_not_checked_row_among_good_ones_is_exit_0_all_not_checked_is_exit_2(self):
        # one ticket (20) has no entry: NOT CHECKED and skipped, 10 and 40 are checked
        self.assertEqual(self.run_main({"10": entry(2), "40": entry(3)}), 0, self.lines)
        self.assertTrue([l for l in self.lines if l.startswith("ticket 20 ") and "NOT CHECKED" in l], self.lines)
        # no ticket has an entry: nothing checkable
        self.assertEqual(self.run_main({}), 2, self.lines)
        # a KV row outside the numbering is a NOT CHECKED line, the good rows still count; with no good row it is exit 2
        rc = self.run_main({"10": entry(2)}, {"10": ROWS["10"]}, ["NOT CHECKED: ticket 5: old numbering"])
        self.assertEqual(rc, 0, self.lines)
        rc = self.run_main({}, {}, ["NOT CHECKED: ticket 5: old numbering"])
        self.assertEqual(rc, 2, self.lines)


if __name__ == "__main__":
    unittest.main()
