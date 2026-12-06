"""Row 2082: merge_event.backfill_plan refuses a gh_state pr outside 1 to 99999999 (-1, 0, 10**400, 100000000) with one NOT CHECKED line and plans no marker; 864 and 99999999 are still planned; --apply writes nothing for a bad pr.
Fake KV only (the helpers of test_g11_merge_marker_backfill are imported, not edited): no live KV, no GitHub, no network."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_g11_merge_marker_backfill import merged  # noqa: E402

BAD = (-1, 0, 10 ** 400)


def row_with(pr):
    r = merged(pr=pr)
    r["pr"] = pr      # the row pr and the gh_state pr are the same value, as on a real merged row
    return r


class PrBound(unittest.TestCase):
    def test_a_pr_out_of_range_is_not_planned(self):
        for pr in BAD:
            plan = me.backfill_plan(fk.kvl({"1": row_with(pr)}).rows())
            self.assertEqual((plan["missing"], len(plan["not_checked"])), ([], 1), repr(pr)[:30])
            self.assertTrue(plan["not_checked"][0].startswith("NOT CHECKED"))

    def test_pr_864_and_the_max_value_are_planned(self):
        for pr in (864, 99999999):
            plan = me.backfill_plan(fk.kvl({"1": row_with(pr)}).rows())
            self.assertEqual((len(plan["missing"]), plan["not_checked"]), (1, []), pr)
            self.assertEqual(plan["missing"][0]["marker"]["pr"], pr)

    def test_apply_writes_nothing_for_a_bad_pr(self):
        for pr in BAD:
            k = fk.kvl({"1": row_with(pr)})
            plan = me.backfill_plan(k.rows())
            res = me.backfill_apply(k, plan)
            self.assertEqual((res["written"], k.bucket.updates), ([], []), repr(pr)[:30])
            self.assertNotIn("merge_event", k.bucket.row("1"))

    def test_the_value_over_the_max_is_not_planned(self):
        plan = me.backfill_plan(fk.kvl({"1": row_with(100000000)}).rows())
        self.assertEqual((plan["missing"], len(plan["not_checked"])), ([], 1))


if __name__ == "__main__":
    unittest.main()
