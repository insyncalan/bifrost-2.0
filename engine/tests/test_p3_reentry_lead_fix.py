"""Row 1897 fix: a facts input that is not a dict never crashes the dry tick, and a stopped ticket is never listed without its owner name."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reentry_tick  # noqa: E402

PASS = {"result": "pass", "failing": []}
ROWS = {"7": {"row": 7, "stage": 1, "stage_numbering": 2, "stopped": {"at": 1, "reason": "r", "by": "x"}}}


def run(rows, facts, lead="B"):
    with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value=PASS):
        return reentry_tick.plan(rows, ["7"], facts, lead, 0, 10)


class Facts(unittest.TestCase):
    def test_a_facts_input_that_is_not_a_dict_does_not_crash(self):
        for facts in ([1], [{"claim": {"owners": ["B"]}}], "x", 5, [[]]):
            got = run(ROWS, facts)
            self.assertEqual(got["enter"], [], facts)
            self.assertEqual([s["ticket"] for s in got["skipped"]], ["7"], facts)

    def test_a_facts_entry_that_is_not_a_dict_does_not_crash(self):
        for entry in ([1], "x", 5, None):
            got = run(ROWS, {"7": entry})
            self.assertEqual(got["enter"], [], entry)
            self.assertEqual([s["ticket"] for s in got["skipped"]], ["7"], entry)

    def test_a_dict_of_facts_still_enters_for_the_claim_lead(self):
        got = run(ROWS, {"7": {"claim": {"owners": ["B"]}}})
        self.assertEqual([(e["lead"], e["ticket"]) for e in got["enter"]], [("B", "7")])


class Name(unittest.TestCase):
    BADROWS = {"7": {"row": 7, "stage": 1, "stage_numbering": 2, "stopped": {"at": "yesterday", "reason": "r", "by": "x"}}}

    def test_a_stopped_ticket_with_a_malformed_stop_is_listed_with_its_owner_name(self):
        for lead in ("A", "B"):
            got = run(self.BADROWS, {"7": {"claim": {"owners": ["B"]}}}, lead)
            self.assertEqual(got["enter"], [])
            why = got["skipped"][0]["why"]
            self.assertIn("B", why[-1])
            self.assertIn("malformed", why[0])

    def test_with_the_owner_not_read_the_listing_says_not_checked(self):
        got = run(self.BADROWS, None)
        self.assertTrue(got["skipped"][0]["why"][-1].startswith("not checked"))
        self.assertEqual(len(got["skipped"][0]["why"]), 2)


if __name__ == "__main__":
    unittest.main()
