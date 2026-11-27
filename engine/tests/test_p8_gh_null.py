"""P8: views_check.py (old mode, read only) when a ledger row's GitHub fact is NULL (the new exporter writes gh = {issue_state: null, pr_state: null, tag: null}).
A null fact is never a match and never silently 'no fact': the check says NOT_CHECKED and counts the rows it could not read. The old behaviour for a row with real facts stays.
Pure functions, no files, no network. Run: cd engine && python3 -m unittest tests.test_p8_gh_null"""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))
NOW = 1795772000
NULL_GH = {"issue_state": None, "pr_state": None, "tag": None}
EMPTY_REL = {"rels": {}}


def check(rows):
    import views_check
    docs = {"release": EMPTY_REL}
    return {v["view"]: v for v in views_check.check_views(rows, {}, docs, {}, NOW)}


def two_way(rows, bodies=None):
    import views_check
    return views_check.two_way(rows, {}, {}, bodies or {}, NOW)


class GhNull(unittest.TestCase):
    def test_g1_a_null_gh_state_row_is_reported_not_checked_never_ok(self):
        v = check({7: {"stage": 3, "gh_state": dict(NULL_GH)}})
        self.assertIn("gh_not_read", v)
        self.assertEqual(v["gh_not_read"]["status"], "NOT_CHECKED")
        self.assertIn("1", v["gh_not_read"]["detail"])
        self.assertIn("7", v["gh_not_read"]["detail"])

    def test_g2_the_exporter_key_gh_is_read_like_gh_state(self):
        v = check({7: {"stage": 3, "gh": dict(NULL_GH)}, 8: {"stage": 3, "gh": None}})
        self.assertEqual(v["gh_not_read"]["status"], "NOT_CHECKED")
        self.assertIn("2", v["gh_not_read"]["detail"])

    def test_g3_a_row_with_a_real_issue_state_missing_from_the_release_view_still_fails(self):
        v = check({7: {"stage": 3, "gh_state": {"issue_state": "open"}}})
        self.assertEqual(v["release_vs_ledger"]["status"], "FAIL")
        self.assertNotIn("gh_not_read", v)

    def test_g4_a_null_row_is_not_counted_as_a_missing_fact_or_a_match(self):
        v = check({7: {"stage": 3, "gh_state": dict(NULL_GH)}})
        self.assertIn("missing from release.json: 0", v["release_vs_ledger"]["detail"])
        self.assertNotEqual(v["gh_not_read"]["status"], "OK")

    def test_g5_two_way_counts_null_rows_as_not_read_and_not_as_checked(self):
        mism, cnt = two_way({7: {"gh_state": dict(NULL_GH)}, 8: {"gh": None}}, bodies={7: {"state": "closed"}})
        self.assertEqual(mism, [])
        self.assertEqual(cnt["checked"], 0)
        self.assertEqual(cnt["not_read"], 2)

    def test_g6_two_way_still_checks_a_row_with_real_facts(self):
        mism, cnt = two_way({7: {"gh_state": {"issue_state": "open"}}}, bodies={7: {"state": "closed"}})
        self.assertEqual(cnt["checked"], 1)
        self.assertEqual(cnt["not_read"], 0)
        self.assertEqual(len(mism), 1)

    def test_g7_run_is_not_ok_when_any_row_was_not_read(self):
        import views_check
        v = views_check.summarise_two_way(dict(checked=0, mismatches=0, not_read=3))
        self.assertEqual(v["status"], "NOT_CHECKED")
        self.assertEqual(views_check.summarise_two_way(dict(checked=2, mismatches=0, not_read=0))["status"], "OK")
        self.assertEqual(views_check.summarise_two_way(dict(checked=2, mismatches=1, not_read=0))["status"], "FAIL")

    def test_g8_missing_key_and_empty_dict_keep_the_old_result(self):
        v = check({7: {"stage": 3}, 8: {"stage": 3, "gh_state": {}}})
        self.assertNotIn("gh_not_read", v)
        self.assertEqual(v["release_vs_ledger"]["status"], "OK")

    def test_g9_a_row_with_the_new_gh_key_and_a_real_fact_is_read_in_the_release_check(self):
        v = check({7: {"stage": 3, "gh": {"issue_state": "open", "pr_state": None, "tag": None}}})
        self.assertNotIn("gh_not_read", v)
        self.assertEqual(v["release_vs_ledger"]["status"], "FAIL")   # a real open issue the release view does not list: read through gh, like gh_state

    def test_g10_a_row_with_the_new_gh_key_and_a_real_fact_is_compared_in_the_two_way_check(self):
        mism, cnt = two_way({7: {"stage": 3, "gh": {"issue_state": "open", "pr_state": None, "tag": None}}}, {7: {"state": "closed"}})
        self.assertEqual(cnt["checked"], 1)
        self.assertEqual([(m["row"], m["field"]) for m in mism], [(7, "issue_state")])


if __name__ == "__main__":
    unittest.main()
