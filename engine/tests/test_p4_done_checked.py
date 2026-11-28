"""P4 done.json: a checked record keeps main's exact LIMIT text and names the command that was run."""
import json
import unittest
from pathlib import Path

DONE = Path(__file__).resolve().parents[2] / "docs" / "p4-lint" / "done.json"

# Exact LIMIT clauses, as on main (55eff07:docs/p4-lint/done.json).
LIMITS = {
    "P4-02": "LIMIT: clauses are covered by the 15 fixture bodies (EXPECTED.tsv) and the shape and list tests; no test beyond the 15 bodies.",
    "P4-03": "LIMIT: the Sonnet call is a stub (NotImplementedError); only the injected runner path ran, no real assessment.",
    "P4-04": "LIMIT: the order is built and checked as data (op issue.comment, key); no real ledger writer or GitHub call ran.",
    "P4-06": "LIMIT: the decider ran for real with node v24; escalation targets are checked as the effects list, no message was sent.",
}
TICKED = ("P4-02", "P4-03", "P4-04", "P4-05", "P4-06")


def _item(item_id):
    return next(i for i in json.loads(DONE.read_text())["items"] if i["id"] == item_id)


class P4DoneChecked(unittest.TestCase):
    def test_checked_output_keeps_main_exact_limit_text(self):
        for item_id, limit in LIMITS.items():
            item = _item(item_id)
            self.assertTrue(item["passes"], item_id)
            self.assertIn(limit, item["checked"]["output"], item_id)

    def test_checked_output_names_the_command_that_was_run(self):
        for item_id in TICKED:
            item = _item(item_id)
            self.assertTrue(item["passes"], item_id)
            self.assertIn(item["command"], item["checked"]["output"], item_id)


if __name__ == "__main__":
    unittest.main()
