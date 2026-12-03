"""Row 2069: the AP8 compare baselines a feed move with no 'from' stage (first seen): it is listed under 'baselined', never a difference.
Pure engine tests over fake moves; nothing here reads or writes the live KV or the live log. No test is skipped."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import stage_events as se  # noqa: E402

T0 = 1_800_000_000
DAY = "02-12-2026"


def mv(row, to, t=T0, frm=None):
    return {"t": t, "hm": "00:00", "dt": "x", "row": row, "title": "", "release": None, "from": frm, "to": to, "basis": "b", "pr": None}


class Baseline(unittest.TestCase):
    def test_a_first_seen_feed_move_is_baselined_not_a_difference(self):
        feed = [mv(r, 2) for r in range(100, 160)]                 # 60 first-seen moves, no log move
        r = se.compare_report(feed, [], DAY, {"start": T0 - 10}, now=T0 + 5000)
        self.assertEqual(r["diffs"], 0)
        self.assertEqual(r["only_old"], [])
        self.assertEqual(r["daily"].get(DAY, 0), 0)
        self.assertEqual(sum(r["daily"].values()), 0)
        self.assertEqual(r["baselined_count"], 60)
        self.assertEqual(len(r["baselined"]), 50)                  # the list is capped at 50, the count is whole
        self.assertEqual(r["baselined"][0], ("100", 2, T0))
        self.assertEqual(r["only_log"], [])
        self.assertEqual(r["matched"], 0)

    def test_a_feed_move_with_a_from_stage_and_no_log_move_is_still_a_difference(self):
        r = se.compare_report([mv(7, 2, frm=1), mv(8, 2, frm=0)], [], DAY, {"start": T0 - 10}, now=T0 + 5000)
        self.assertEqual(r["diffs"], 2)                            # a from stage of 0 is a stage, not first seen
        self.assertEqual(r["only_old"], [("7", 2, T0), ("8", 2, T0)])
        self.assertEqual(r["baselined"], [])
        self.assertEqual(r["baselined_count"], 0)

    def test_a_feed_move_with_no_from_key_and_no_log_move_is_still_a_difference(self):
        m = mv(9, 2)
        del m["from"]                                              # a missing key is not first seen: only an explicit None is
        r = se.compare_report([m], [], DAY, {"start": T0 - 10}, now=T0 + 5000)
        self.assertEqual(r["diffs"], 1)
        self.assertEqual(r["only_old"], [("9", 2, T0)])
        self.assertEqual(r["baselined"], [])
        self.assertEqual(r["baselined_count"], 0)

    def test_a_first_seen_move_that_pairs_stays_matched(self):
        r = se.compare_report([mv(5, 1, T0 + 30)], [mv(5, 1, T0, frm=0)], DAY, {"start": T0 - 10}, now=T0 + 5000)
        self.assertEqual(r["matched"], 1)
        self.assertEqual(r["baselined"], [])
        self.assertEqual(r["baselined_count"], 0)
        self.assertEqual(r["diffs"], 0)


if __name__ == "__main__":
    unittest.main()
