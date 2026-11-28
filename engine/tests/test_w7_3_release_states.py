"""W7-3: a revert of a Released row asks for a NEW Backlog ticket; a failed done-check inside the tag asks for a P0 fix ticket. The request is only returned: nothing is written."""
import unittest

from bifrost import decide as d

RELEASED = {"state": "6", "work": "active", "done_check_failed": False}
EV = {"type": "PR_REVERTED", "id": "evt-9", "ticket": "R-1"}


class TicketRequests(unittest.TestCase):
    def test_revert_of_a_released_row_asks_for_one_new_backlog_ticket(self):
        before = dict(RELEASED)
        a = d.decide(RELEASED, EV)
        self.assertTrue(a["ok"], a)
        self.assertEqual(RELEASED, before)
        self.assertEqual(a["state"]["state"], "6")
        reqs = d.ticket_requests(a, EV)
        self.assertEqual([(r["kind"], r["state"], r["source_event"]) for r in reqs], [("new", "0", "evt-9")])
        self.assertIn("R-1", reqs[0]["title"])

    def test_failed_done_check_asks_for_one_p0_ticket_at_backlog(self):
        ev = {"type": "RELEASE_CHECK_PASSED", "id": "evt-3", "ticket": "R-2"}
        a = d.decide({"state": "5", "work": "active", "done_check_failed": True}, ev)
        reqs = d.ticket_requests(a, ev)
        self.assertEqual([(r["kind"], r["state"], r["priority"]) for r in reqs], [("p0_fix", "0", "P0")])

    def test_same_event_gives_the_same_request_id_and_another_event_another(self):
        other = dict(EV, id="evt-10")
        one = d.ticket_requests(d.decide(RELEASED, EV), EV)[0]["id"]
        self.assertEqual(one, d.ticket_requests(d.decide(RELEASED, EV), EV)[0]["id"])
        self.assertNotEqual(one, d.ticket_requests(d.decide(RELEASED, other), other)[0]["id"])

    def test_event_without_id_raises_and_a_decision_without_the_effect_gives_none(self):
        with self.assertRaises(ValueError):
            d.ticket_requests(d.decide(RELEASED, EV), {"type": "PR_REVERTED", "ticket": "R-1"})
        ev = {"type": "RELEASE_CHECK_PASSED", "id": "evt-4"}
        ok = d.decide({"state": "5", "work": "active", "done_check_failed": False}, ev)
        self.assertEqual(d.ticket_requests(ok, ev), [])


if __name__ == "__main__":
    unittest.main()
