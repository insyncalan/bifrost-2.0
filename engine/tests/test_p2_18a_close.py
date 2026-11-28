"""P2-18a-6 (tests first): a close row and a closed state, late facts waiting. Names chosen here, to be kept or renamed by the builder in the same PR:
state CLOSED (final), event TICKET_CLOSED with reason superseded | duplicate | not_planned | shipped; `shipped` only from 6 Released
(old rule: not planned and duplicate are never shipped, a row not delivered is not shipped). A late fact on a closed row is kept, not applied:
the state stays CLOSED and the effect is {"late_fact": True}. Reopen and dispose are not in this row.
Run: cd engine && python3 -m unittest tests.test_p2_18a_close"""
import json
import subprocess
import unittest

from bifrost import decider

ROOT = decider.ROOT
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())
OPEN = ("0", "1", "2", "3", "4", "4R", "5", "6")


def st(state, work="active", failed=False):
    return {"state": state, "work": work, "done_check_failed": failed}


class TestCloseRow(unittest.TestCase):
    def test_closed_is_a_state_and_a_final_state(self):
        self.assertIn("CLOSED", RULES["states"])
        self.assertIn("CLOSED", RULES["final"])

    def test_superseded_duplicate_not_planned_close_from_every_open_state(self):
        for reason in ("superseded", "duplicate", "not_planned"):
            for frm in OPEN:
                with self.subTest(reason=reason, frm=frm):
                    got = decider.decide(st(frm), {"type": "TICKET_CLOSED", "reason": reason})
                    self.assertTrue(got["ok"], got)
                    self.assertEqual(got["state"], st("CLOSED"))
                    self.assertIsNotNone(got["row"])

    def test_shipped_closes_a_released_ticket(self):
        got = decider.decide(st("6"), {"type": "TICKET_CLOSED", "reason": "shipped"})
        self.assertEqual((got["ok"], got["state"]), (True, st("CLOSED")))

    def test_shipped_is_refused_before_release(self):
        for frm in ("0", "2", "5"):
            with self.subTest(frm=frm):
                got = decider.decide(st(frm), {"type": "TICKET_CLOSED", "reason": "shipped"})
                self.assertEqual((got["ok"], got["state"], got["refused"]), (False, st(frm), f"no row for state {frm} and event TICKET_CLOSED"))

    def test_an_unknown_reason_is_refused(self):
        got = decider.decide(st("2"), {"type": "TICKET_CLOSED", "reason": "bored"})
        self.assertEqual((got["ok"], got["state"]), (False, st("2")))

    def test_a_late_fact_is_kept_not_applied(self):
        for ev in ("PR_REVERTED", "HEAD_CHANGED", "BODY_CHANGED"):
            with self.subTest(event=ev):
                got = decider.decide(st("CLOSED"), {"type": ev, "github_fact": True})
                self.assertEqual((got["ok"], got["state"], got["effects"]), (True, st("CLOSED"), {"late_fact": True}))

    def test_an_ordinary_event_on_a_closed_ticket_is_refused(self):
        got = decider.decide(st("CLOSED"), {"type": "QA_PASSED"})
        self.assertEqual((got["ok"], got["state"], got["refused"]), (False, st("CLOSED"), "no row for state CLOSED and event QA_PASSED"))

    def test_routes_still_reach_every_state_including_closed(self):
        p = subprocess.run(["node", "engine/xstate/routes.mjs"], cwd=ROOT, capture_output=True, text=True)
        out = json.loads(p.stdout)
        self.assertEqual((p.returncode, out["unreachable"], out["dead_ends"]), (0, [], []))
        self.assertIn("CLOSED", out["reachable"])
        self.assertEqual(out["final"], ["6", "REV", "CLOSED"])


if __name__ == "__main__":
    unittest.main()
