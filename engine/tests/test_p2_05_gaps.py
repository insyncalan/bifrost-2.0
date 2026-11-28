"""P2-05 gaps vs the design transition list. Run: cd engine && python3 -m unittest tests.test_p2_05_gaps"""
import json
import unittest

from bifrost import decider

RULES = json.loads((decider.ROOT / "rules" / "transitions.json").read_text())


class Gaps(unittest.TestCase):
    def test_1_release_pass_with_done_check_failed_takes_the_p0_fix_row(self):
        a = decider.decide({"state": "5", "work": "active", "done_check_failed": True}, {"type": "RELEASE_CHECK_PASSED"})
        self.assertTrue(a["ok"])
        self.assertEqual(a["state"]["state"], "6")
        self.assertTrue(a["effects"].get("p0_fix_ticket"))

    def test_2_release_pass_with_done_check_ok_makes_no_p0_fix_ticket(self):
        a = decider.decide({"state": "5", "work": "active", "done_check_failed": False}, {"type": "RELEASE_CHECK_PASSED"})
        self.assertEqual(a["state"]["state"], "6")
        self.assertFalse(a["effects"].get("p0_fix_ticket"))

    def test_3_mac_not_run_on_released_files_a_tech_debt_ticket(self):
        a = decider.decide({"state": "6", "work": "active", "done_check_failed": False}, {"type": "MAC_NOT_RUN"})
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["state"]["state"], "6")
        self.assertTrue(a["effects"].get("tech_debt_ticket"))
        self.assertNotIn("p0_fix_ticket", a["effects"])
        self.assertEqual(a["effects"], {"tech_debt_ticket": True})

    def test_3b_mac_check_failed_on_released_files_a_tech_debt_ticket_and_no_fix_ticket(self):
        a = decider.decide({"state": "6", "work": "active", "done_check_failed": False}, {"type": "MAC_CHECK_FAILED"})
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["state"]["state"], "6")
        self.assertEqual(a["row"], "T33")
        self.assertNotIn("p0_fix_ticket", a["effects"])
        self.assertEqual(a["effects"], {"tech_debt_ticket": True})

    def test_4_every_design_row_event_has_a_json_row(self):
        events = {r["event"] for r in RULES["rows"]}
        for e in ("MAC_CHECK_FAILED", "MAC_NOT_RUN", "HOLD_SET", "HOLD_RELEASED", "PR_REVERTED", "MERGED", "RELEASE_PUBLISHED"):
            self.assertIn(e, events)


if __name__ == "__main__":
    unittest.main()
