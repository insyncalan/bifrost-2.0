"""25-11 10:45, ALAN (the other product faults of Lang's read of 4a2ae7b): finding 16 (E4, Lang, the Head M20599, PROVISIONAL): a drift told after a revert on an open row (ALAN 35 B, FINAL) says its own line on the row, and the Head is told, as a drift of a merged
row does; 17: it ends the wait at 4 for a new head; 5: after a revert the same PR number is not taken again (ruling f), so such a drift is not lost and no merge follows on the evidence before it."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_builder_rule_25_11 import merge, opened, up  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from test_told_order_25_11 import DRIFT, REVERT  # noqa: E402
from xhelpers import H1, H2, POINTS, XT  # noqa: E402

LINE = "merge drift detected"


class Line(unittest.TestCase):
    def test_its_own_line_and_the_head_is_told(self):
        for over in ({}, {"pr": 2100}, {"pr": "2100"}):
            t = XT(7)
            t.do("CI", dict(REVERT))
            t.do("CI", dict(DRIFT, **over))
            self.assertEqual((t.stage, t.s["blocked_by"]), (2, LINE), over)
            self.assertEqual((t.s["last_void"]["event"], t.s["last_void"]["notify"]), ("DRIFT_DETECTED", ["Head", "Product Manager"]))
            u = XT(7)                                                                                  # as of a merged row
            u.do("CI", dict(DRIFT))
            self.assertEqual({k: v for k, v in t.s["last_void"].items() if k != "ts"}, {k: v for k, v in u.s["last_void"].items() if k != "ts"})

    def test_it_goes_with_the_new_map_and_scan(self):
        t = XT(7)
        t.do("CI", dict(REVERT))
        t.do("CI", dict(DRIFT))
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})                                              # (the line stays until the row is above 2, as of a merged row)
        self.assertNotIn(LINE, t.s["blocked_by"])
        self.assertEqual((t.stage, t.s["last_void"]), (3, None))
        self.assertIsNone(up(t, H1, "r9"))
        self.assertIsNone(merge(t, H1))

    def test_at_a_reopening_and_the_same_rebuilt(self):
        t = L(7)
        t.do("Head", dict(CLOSE))
        for ev in (REVERT, DRIFT):
            t.do("CI", dict(ev))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], t.s["blocked_by"], t.s["last_void"]["notify"]), (2, LINE, ["Head", "Product Manager"]))
        self.assertTrue(t.rebuilt_equal())

    def test_below_stage_2_the_row_s_own_stage_stands(self):
        t = XT(7)
        t.do("CI", dict(REVERT))
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        t.do("CI", dict(DRIFT))
        self.assertEqual((t.stage, t.s["blocked_by"]), (1, LINE))

    def test_the_wait_for_a_new_head_ends(self):
        t = XT(7)
        t.do("CI", dict(REVERT))
        self.assertIsNone(up(t, H1, "r9"))
        self.assertEqual(t.stage, 5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H2))
        t.do("CI", dict(DRIFT))
        self.assertEqual((t.stage, t.s["new_head_at_5"], t.s["blocked_by"]), (2, None, LINE))
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertEqual(t.stage, 2)                                                                   # (it was shown at 4 with no scan)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual(t.stage, 3)


class SameNumber(unittest.TestCase):
    def test_the_drift_is_not_lost_with_the_same_number(self):
        for over in ({}, {"pr": 2100}):
            t = XT(7)
            t.do("CI", dict(REVERT))
            self.assertIn("still open", opened(t, 2100, H1) or "")
            self.assertIsNone(up(t, H1, "r9"))
            t.do("CI", dict(DRIFT, **over))
            self.assertIsNotNone(merge(t, H1), over)
            self.assertEqual((t.stage, t.s["map"], t.s["read"], t.s["merge_state"]), (2, None, None, None))


if __name__ == "__main__":
    unittest.main()
