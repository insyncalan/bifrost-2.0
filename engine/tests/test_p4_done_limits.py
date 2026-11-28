"""P4 done.json: a checked record keeps the LIMIT text of its item (what the test did not cover). P4-02 must say its LIMIT."""
import json
import unittest
from pathlib import Path

DONE = Path(__file__).resolve().parents[2] / "docs" / "p4-lint" / "done.json"


def _item(item_id):
    return next(i for i in json.loads(DONE.read_text())["items"] if i["id"] == item_id)


class P4DoneLimits(unittest.TestCase):
    def test_p4_02_checked_record_keeps_its_limit_text(self):
        item = _item("P4-02")
        self.assertTrue(item["passes"])
        out = item["checked"]["output"]
        self.assertIn(
            "LIMIT: clauses are covered by the 15 fixture bodies (EXPECTED.tsv) and the shape and list tests; no test beyond the 15 bodies.",
            out,
        )

    def test_p4_06_checked_record_keeps_its_limit_text(self):
        item = _item("P4-06")
        self.assertTrue(item["passes"])
        self.assertIn(
            "LIMIT: the decider ran for real with node v24; escalation targets are checked as the effects list, no message was sent.",
            item["checked"]["output"],
        )

    def test_p4_03_04_06_checked_records_keep_a_limit(self):
        for item_id in ("P4-03", "P4-04", "P4-06"):
            self.assertIn("LIMIT", _item(item_id)["checked"]["output"], item_id)


if __name__ == "__main__":
    unittest.main()
