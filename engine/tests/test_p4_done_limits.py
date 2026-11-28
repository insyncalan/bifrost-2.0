"""P4 done.json: a checked record keeps the exact LIMIT text of its item as on main (what the test did not cover)."""
import json
import unittest
from pathlib import Path

DONE = Path(__file__).resolve().parents[2] / "docs" / "p4-lint" / "done.json"

LIMITS = {
    "P4-02": "LIMIT: clauses are covered by the 15 fixture bodies (EXPECTED.tsv) and the shape and list tests; no test beyond the 15 bodies.",
    "P4-03": "LIMIT: the Sonnet call is a stub (NotImplementedError); only the injected runner path ran, no real assessment.",
    "P4-04": "LIMIT: the order is built and checked as data (op issue.comment, key); no real ledger writer or GitHub call ran.",
    "P4-06": "LIMIT: the decider ran for real with node v24; escalation targets are checked as the effects list, no message was sent.",
}


def _item(item_id):
    return next(i for i in json.loads(DONE.read_text())["items"] if i["id"] == item_id)


class P4DoneLimits(unittest.TestCase):
    def test_p4_02_checked_record_keeps_its_limit_text(self):
        item = _item("P4-02")
        self.assertTrue(item["passes"])
        self.assertIn(LIMITS["P4-02"], item["checked"]["output"])

    def test_p4_06_checked_record_keeps_its_limit_text(self):
        item = _item("P4-06")
        self.assertTrue(item["passes"])
        self.assertIn(LIMITS["P4-06"], item["checked"]["output"])

    def test_p4_03_04_checked_records_keep_main_exact_limit_text(self):
        for item_id in ("P4-03", "P4-04"):
            self.assertIn(LIMITS[item_id], _item(item_id)["checked"]["output"], item_id)

    def test_p4_02_03_04_06_checked_records_keep_main_exact_limit_text(self):
        for item_id, limit in LIMITS.items():
            self.assertIn(limit, _item(item_id)["checked"]["output"], item_id)


if __name__ == "__main__":
    unittest.main()
