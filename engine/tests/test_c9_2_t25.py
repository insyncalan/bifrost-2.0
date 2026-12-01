"""C9-2: T25, the drop decision on a held rework ticket sends it back to Ready for Build; T24 still sends the build_lead route to stage 2."""
import unittest

from bifrost import decide as d


def held(state="4R", work="hold"):
    return {"state": state, "work": work, "done_check_failed": False}


def decision(route, actor):
    return {"type": "DECISION_RECORDED", "route": route, "actor": actor}


class DropDecision(unittest.TestCase):
    def test_wanda_or_alan_drop_sends_a_held_ticket_to_ready_for_build_active(self):
        for actor in ("Wanda", "Alan"):
            with self.subTest(actor=actor):
                got = d.decide(held(), decision("drop", actor))
                self.assertTrue(got["ok"], got)
                self.assertEqual(got["row"], "T25")
                self.assertEqual((got["state"]["state"], got["state"]["work"]), ("1", "active"))

    def test_another_actor_or_another_route_is_refused_and_the_ticket_stays_held(self):
        for ev in (decision("drop", "Stark"), decision("drop", "lead"), decision("keep", "Wanda"), decision("keep", "Alan")):
            with self.subTest(ev=ev):
                got = d.decide(held(), ev)
                self.assertFalse(got["ok"], got)
                self.assertEqual(got.get("state", held()), held())

    def test_a_ticket_at_4r_that_is_not_held_is_refused(self):
        for actor in ("Wanda", "Alan"):
            got = d.decide(held(work="active"), decision("drop", actor))
            self.assertFalse(got["ok"], got)

    def test_the_build_lead_route_still_goes_to_stage_2(self):
        got = d.decide(held(), decision("build_lead", "Wanda"))
        self.assertEqual((got["ok"], got["row"], got["state"]["state"], got["state"]["work"]), (True, "T24", "2", "active"))


if __name__ == "__main__":
    unittest.main()
