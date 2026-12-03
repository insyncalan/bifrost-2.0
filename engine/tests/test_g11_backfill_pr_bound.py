"""Row 2082: the merge marker backfill plans a PR number only from 1 to 10**7. Anything else (0, negative, a bool, over the max, a string, none) is NOT CHECKED with the text 'gh_state has no readable pr' and nothing is written."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_g11_merge_marker_backfill import merged  # noqa: E402

def row(pr):
    r = merged(pr=pr)
    r.pop("pr", None)      # the row has no pr of its own: only gh_state decides
    return r


BAD = (0, -1, True, 10 ** 7 + 1, "864", None)


class PrBound(unittest.TestCase):
    def test_a_pr_out_of_range_is_not_planned(self):
        for pr in BAD:
            k = fk.kvl({"1": row(pr)})
            plan = me.backfill_plan(k.rows())
            self.assertEqual(plan["missing"], [], repr(pr))
            self.assertEqual(plan["not_checked"], ["NOT CHECKED: ticket 1: gh_state has no readable pr"], repr(pr))

    def test_apply_writes_nothing_for_a_bad_pr(self):
        for pr in BAD:
            k = fk.kvl({"1": row(pr)})
            plan = me.backfill_plan(k.rows())
            res = me.backfill_apply(k, plan)
            self.assertEqual((res["written"], res["changed"], k.bucket.updates), ([], [], []), repr(pr))
            self.assertNotIn("merge_event", k.bucket.row("1"), repr(pr))

    def test_pr_864_and_the_max_value_are_planned(self):
        for pr in (864, 10 ** 7):
            k = fk.kvl({"1": row(pr)})
            plan = me.backfill_plan(k.rows())
            self.assertEqual([m["marker"]["pr"] for m in plan["missing"]], [pr])
            self.assertEqual(plan["not_checked"], [])

    def test_the_value_over_the_max_is_not_planned(self):
        plan = me.backfill_plan(fk.kvl({"1": row(10 ** 7 + 1)}).rows())
        self.assertEqual(plan["missing"], [])
        self.assertEqual(len(plan["not_checked"]), 1)


if __name__ == "__main__":
    unittest.main()
