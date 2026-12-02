"""The pure parts of live_kv/live_kv_check.py (table, outside-the-rules list, missing R2 fields) on plain dicts of rows: no bucket, no store."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from live_kv import live_kv_check as c  # noqa: E402

ROWS = {
    "1": {"stage": 0, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "ready_hash": "h"}, "3": {"stage": 3, "stage_numbering": 2}, "4": {"stage": 3, "stage_numbering": 2, "sub_state": "qa", "entry_head": "e"},
    "5": {"stage": 4, "stage_numbering": 2}, "6": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"}, "7": {"stage": 5, "stage_numbering": 2}, "8": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}, "9": {"stage": 2, "stage_numbering": 2, "sub_state": "bogus"},
}


class T(unittest.TestCase):
    def test_table(self):
        t = c.stage_table(ROWS)
        self.assertIn((3, 3, True, 1), t)      # no sub_state: provisional
        self.assertIn((3, 3, False, 1), t)     # sub_state qa
        self.assertIn((4, 4, True, 1), t)
        self.assertIn((4, 4, False, 1), t)     # rework reads as 4
        self.assertIn((5, 5, False, 1), t)
        self.assertIn((1, None, False, 1), t)  # 8: pair outside the rules
        self.assertEqual(sum(n for *_, n in t), len(ROWS))

    def test_outside(self):
        self.assertEqual(c.outside_rules(ROWS), [("8", 1, "qa"), ("9", 2, "bogus")])
        self.assertEqual(c.outside_rules({}), [])

    def test_r2(self):
        self.assertEqual(c.missing_r2(ROWS), {"ready_hash": 8, "entry_head": 8})
        self.assertEqual(c.missing_r2({}), {"ready_hash": 0, "entry_head": 0})

    def test_lines(self):
        L = c.summary_lines(ROWS)
        self.assertEqual(L[0], "rows: 9")
        self.assertTrue(any("outside the stage rules (NOT CHECKED): 2" in x for x in L))
        self.assertTrue(any("missing ready_hash: 8, missing entry_head: 8" in x for x in L))


if __name__ == "__main__":
    unittest.main()
