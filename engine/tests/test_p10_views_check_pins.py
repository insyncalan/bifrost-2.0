"""P10 D8 views_check (old mode, pure functions, no files, no network): pins for boundaries and branches that no other test reached.
Age limit 600 s (feed 1000 s): exactly at the limit is OK, one second over is FAIL. A view file that is not valid JSON is FAIL. ledger.json may differ by 3 rows, not by 4.
An open PR missing from the keeper open list is a mismatch. The release_vs_ledger detail states the exact number of rows below the facts stage.
Run: cd engine/tests && PYTHONPATH=.. python3 -m unittest test_p10_views_check_pins"""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))
NOW = 1795772000


def check(rows, docs, ages):
    import views_check
    return {v["view"]: v for v in views_check.check_views(rows, {}, docs, ages, NOW)}


class Pins(unittest.TestCase):
    def test_age_boundary_600_and_feed_1000(self):
        docs = {"release": {"rels": {}}, "gate_results": {}, "feed": {}}
        v = check({}, docs, {"gate_results": 600, "feed": 1000})
        self.assertEqual(v["gate_results"]["status"], "OK")
        self.assertEqual(v["feed"]["status"], "OK")
        v = check({}, docs, {"gate_results": 601, "feed": 1001})
        self.assertEqual(v["gate_results"]["status"], "FAIL")
        self.assertEqual(v["gate_results"]["detail"], "older than 600 s")
        self.assertEqual(v["feed"]["status"], "FAIL")
        self.assertEqual(v["feed"]["detail"], "older than 1000 s")

    def test_view_that_is_not_valid_json_fails(self):
        docs = {"release": {"rels": {}}, "gate_results": None}
        v = check({}, docs, {"gate_results": 5})
        self.assertEqual(v["gate_results"]["status"], "FAIL")
        self.assertEqual(v["gate_results"]["detail"], "missing or unreadable")

    def test_ledger_json_row_count_tolerance_3_ok_4_fail(self):
        rows = {i: {} for i in range(1, 11)}
        docs = {"release": {"rels": {}}, "ledger_json": {"rows": list(range(7))}}
        self.assertEqual(check(rows, docs, {})["ledger_json_vs_ledger"]["status"], "OK")
        docs = {"release": {"rels": {}}, "ledger_json": {"rows": list(range(6))}}
        self.assertEqual(check(rows, docs, {})["ledger_json_vs_ledger"]["status"], "FAIL")

    def test_open_pr_absent_from_keeper_open_list_is_a_mismatch(self):
        import views_check
        rows = {1: {"gh_state": {"pr": 50, "pr_state": "open", "issue_state": "open"}}}
        mism, cnt = views_check.two_way(rows, {"_keeper_prs": {"open": []}}, {}, {}, NOW)
        self.assertEqual(len(mism), 1)
        self.assertEqual(mism[0]["other"], "PR 50 not in _keeper_prs open list")
        mism, cnt = views_check.two_way(rows, {"_keeper_prs": {"open": [{"number": 50}]}}, {}, {}, NOW)
        self.assertEqual(mism, [])

    def test_release_vs_ledger_detail_counts_rows_below_facts_stage(self):
        rel = {"rels": {"v1": [{"id": 5, "gh_stage": 4}, {"id": 6, "gh_stage": 4}, {"id": 7, "gh_stage": 2}]}}
        rows = {5: {"stage": 2}, 6: {"stage": 3}, 7: {"stage": 2}}
        d = check(rows, {"release": rel}, {})["release_vs_ledger"]["detail"]
        self.assertTrue(d.endswith("rows below the facts stage (ledger sync raises them): 2"), d)


if __name__ == "__main__":
    unittest.main()
