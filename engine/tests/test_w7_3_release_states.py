"""W7-3: no extra release state. A reverted Released row stays Released and makes a new Backlog ticket; a failed merge done-check inside the tag stays Released with a listed note and one P0 fix ticket."""
import unittest

from bifrost import decide as d

RELEASED = {"state": "6", "work": "active", "done_check_failed": False}
MERGED_FAILED = {"state": "5", "work": "active", "done_check_failed": True}


class ReleasedStates(unittest.TestCase):
    def test_revert_of_a_released_row_keeps_it_released_and_asks_for_a_backlog_ticket(self):
        ev = {"type": "PR_REVERTED", "id": "evt-9", "ticket": "R-1"}
        a = d.decide(RELEASED, ev)
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["state"]["state"], "6")
        reqs = d.ticket_requests(a, ev)
        self.assertEqual([(r["state"], r["source_event"]) for r in reqs], [("0", "evt-9")])

    def test_same_event_twice_gives_the_same_request_id(self):
        ev = {"type": "PR_REVERTED", "id": "evt-9", "ticket": "R-1"}
        a = d.decide(RELEASED, ev)
        self.assertEqual(d.ticket_requests(a, ev)[0]["id"], d.ticket_requests(d.decide(RELEASED, ev), ev)[0]["id"])
        other = dict(ev, id="evt-10")
        self.assertNotEqual(d.ticket_requests(a, ev)[0]["id"], d.ticket_requests(d.decide(RELEASED, other), other)[0]["id"])

    def test_failed_done_check_inside_the_tag_stays_released_listed_with_one_p0_request(self):
        ev = {"type": "RELEASE_CHECK_PASSED", "id": "evt-3", "ticket": "R-2"}
        a = d.decide(MERGED_FAILED, ev)
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["state"]["state"], "6")
        self.assertTrue(a["effects"].get("listed"))
        reqs = d.ticket_requests(a, ev)
        self.assertEqual(len(reqs), 1)
        self.assertEqual((reqs[0]["priority"], reqs[0]["state"]), ("P0", "0"))

    def test_a_decision_with_no_ticket_effect_makes_no_request(self):
        ev = {"type": "RELEASE_CHECK_PASSED", "id": "evt-4"}
        self.assertEqual(d.ticket_requests(d.decide({"state": "5", "work": "active", "done_check_failed": False}, ev), ev), [])


if __name__ == "__main__":
    unittest.main()
