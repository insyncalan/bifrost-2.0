"""Row 1897: a stopped ticket keeps the lead of its claim file; re-entry never hands it to another lead."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reentry_tick  # noqa: E402
from bifrost import pickup  # noqa: E402

OK = lambda t, lead: {"result": "pass", "failing": []}  # noqa: E731


def names(plan):
    return {t: " ".join(c) for t, c in plan["skipped"]}


class Lead(unittest.TestCase):
    def test_a_stopped_ticket_is_entered_for_its_claim_lead(self):
        p = pickup.pickup_plan({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual(p["entries"], [("B", "7")])
        self.assertEqual(p["skipped"], [])

    def test_another_lead_with_a_free_slot_is_not_offered_it(self):
        p = pickup.pickup_plan({"A": 0, "B": 0}, ["A", "B"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual([e for e in p["entries"] if e[0] == "A"], [])
        p = pickup.pickup_plan({"A": 0}, ["A"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual(p["entries"], [])
        self.assertIn("B", names(p)["7"])

    def test_a_full_lead_does_not_pass_its_stopped_ticket_on(self):
        p = pickup.pickup_plan({"A": 0, "B": 10}, ["B", "A"], ["7"], 10, OK, {"7": "B"})
        self.assertEqual(p["entries"], [])
        self.assertEqual([t for t, _ in p["skipped"]], ["7"])
        self.assertIn("B", names(p)["7"])

    def test_an_unread_claim_lead_is_not_checked_and_not_offered(self):
        p = pickup.pickup_plan({"A": 0}, ["A"], ["7"], 10, OK, {"7": None})
        self.assertEqual(p["entries"], [])
        self.assertTrue(names(p)["7"].startswith("not checked"))

    def test_a_ticket_that_is_not_stopped_goes_to_any_lead(self):
        p = pickup.pickup_plan({"A": 0, "B": 0}, ["A", "B"], ["7", "8"], 10, OK, {"8": "B"})
        self.assertEqual(p["entries"], [("A", "7"), ("B", "8")])

    def test_the_check_names_stay_first_and_the_lead_follows(self):
        bad = lambda t, lead: {"result": "fail", "failing": [{"check": "hash_matches"}]}  # noqa: E731
        p = pickup.pickup_plan({"A": 0}, ["A"], ["7"], 10, bad, {"7": "B"})
        self.assertEqual(p["skipped"][0][1][0], "hash_matches")
        self.assertIn("B", p["skipped"][0][1][1])

    def test_the_listing_does_not_depend_on_the_order_of_the_leads(self):
        bad = lambda t, lead: {"result": "fail", "failing": [{"check": "hash_matches"}]}  # noqa: E731
        got = [pickup.pickup_plan({"A": 0, "B": 0, "C": 0}, ls, ["7"], 10, bad, {"7": "B"})["skipped"]
               for ls in (["A", "B", "C"], ["B", "A", "C"], ["C", "B", "A"])]
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0], got[2])
        self.assertEqual(got[0][0][1][0], "hash_matches")
        self.assertIn("B", got[0][0][1][1])


class Order(unittest.TestCase):
    def test_the_order_and_the_limit_are_unchanged(self):
        st = [("9", 300, "A"), ("5", 100, "B"), ("7", 200, None)]
        self.assertEqual(pickup.reentry_queue(st, ["1", "5", "2"]), ["5", "7", "9", "1", "2"])
        self.assertEqual(pickup.reentry_queue([(t, a) for t, a, _ in st], ["1"]), ["5", "7", "9", "1"])
        q = [str(i) for i in range(20)]
        self.assertEqual(len(pickup.pickup_plan({"A": 0}, ["A"], q, 10, OK)["entries"]), 10)


class Tick(unittest.TestCase):
    ROWS = {"7": {"row": 7, "stage": 1, "stopped": {"at": 1, "reason": "r", "by": "x"}}}

    def run_for(self, lead, owners):
        facts = {"7": {"claim": {"owners": owners}}}
        with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value={"result": "pass", "failing": []}):
            return reentry_tick.plan(self.ROWS, [], facts, lead, 0, 10)

    def test_the_dry_tick_enters_a_stopped_ticket_for_its_claim_lead(self):
        own = self.run_for("B", ["B"])
        self.assertEqual([(e["lead"], e["ticket"]) for e in own["enter"]], [("B", "7")])
        other = self.run_for("A", ["B"])
        self.assertEqual(other["enter"], [])
        self.assertIn("B", " ".join(other["skipped"][0]["why"]))
        self.assertEqual(self.run_for("B", ["B", "C"])["enter"], [])


if __name__ == "__main__":
    unittest.main()
