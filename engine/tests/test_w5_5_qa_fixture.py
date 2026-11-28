"""W5-5 QA Server fixture, the PASS side: two small tests that pass on main and delete nothing. It exists so the QA run on the QA Server has a PR that must pass; it is never merged.
Run: cd engine && python3 -m unittest tests.test_w5_5_qa_fixture"""
import json
import unittest
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent.parent / "rules" / "transitions.json"


class QaFixturePass(unittest.TestCase):
    def test_every_transition_row_names_an_id_an_event_and_a_target(self):
        rows = json.loads(RULES.read_text(encoding="utf-8"))["rows"]
        self.assertGreater(len(rows), 0)
        for row in rows:
            for key in ("id", "from", "event", "to"):
                self.assertIn(key, row, row.get("id"))

    def test_the_transition_row_ids_are_unique(self):
        ids = [row["id"] for row in json.loads(RULES.read_text(encoding="utf-8"))["rows"]]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
