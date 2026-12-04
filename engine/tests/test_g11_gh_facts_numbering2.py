"""Row 2104 (G11 V6): gh_facts_collect.ticket_for_pr decides by the ENGINE stage (kv_ledger.row_engine_stage), not by the raw KV stage.
A stage_numbering 2 row at Merged (5) or Released (6) must not match an open PR; engine stages 2 to 4 still match; an old-numbering row keeps its result.
ticket_for_pr is a pure function of the rows dict, so each test calls it directly (no KV, no network, no clock)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import gh_facts_collect as c  # noqa: E402

PR = 7
NO_NUM2 = "PR 7: NOT CHECKED: ticket 1881: stage_numbering None is not 2"   # KV is all numbering 2 (Jarvis ruling for Alan, row 2104)


def one(row):
    return c.ticket_for_pr({"1881": dict(row, pr=PR)}, PR)


class Num2(unittest.TestCase):
    def test_a_merged_numbering_2_row_is_not_matched(self):
        for stage in (5, 6):
            with self.subTest(stage=stage):
                self.assertEqual(one({"stage": stage, "stage_numbering": 2}),
                                 (None, "PR 7: NOT CHECKED: KV row 1881 is at KV stage %d, not 2 to 6" % stage))

    def test_engine_stages_2_to_4_still_match(self):
        for stage, sub in ((2, None), (3, "qa"), (4, "ready_to_merge")):
            with self.subTest(stage=stage):
                self.assertEqual(one({"stage": stage, "stage_numbering": 2, "sub_state": sub}), ("1881", None))

    def test_old_numbering_rows_are_unchanged(self):
        # a row without stage_numbering 2 is refused whatever its stage: KV is all numbering 2 now
        for stage, sub in ((2, None), (3, "qa"), (4, "ready_to_merge"), (4, "rework"), (5, None), (6, None)):
            with self.subTest(stage=stage, sub=sub):
                self.assertEqual(one({"stage": stage, "sub_state": sub}), (None, NO_NUM2))
        for stage in (0, 1, 7, 8):
            with self.subTest(stage=stage):
                self.assertEqual(one({"stage": stage}), (None, NO_NUM2))


if __name__ == "__main__":
    unittest.main()
