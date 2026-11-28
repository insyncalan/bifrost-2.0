"""P2-18a-3: the row that clears `work: escalated` (old LOOP_RESOLVED; resolvers from rulesets.py LOOP_RESOLVERS, mapped to ledger roles).
Run: cd engine && python3 -m unittest tests.test_p2_18a_loop_resolved
Mapping: three of the five old resolver roles keep a ledger role (the three in RESOLVERS below). The other two (the field engineer and the product manager) are not in LEDGER_ROLES, so they have no ledger identity here (design decision, reported)."""
import json
import unittest
from pathlib import Path

from bifrost import decider, rowcheck, roles

REPO = Path(__file__).resolve().parents[2]
RULES = json.loads((REPO / "rules" / "transitions.json").read_text())
RESOLVERS = ["Jarvis", "Wanda", "Alan"]
OTHERS = tuple(r for r in roles.LEDGER_ROLES if r not in RESOLVERS) + ("",)
ESCALATING = ("2", "3", "4", "4R")      # T09 leaves work escalated in 2; T14 in 2, 3, 4, 4R


def at(state, work="escalated"):
    return {"state": state, "work": work, "done_check_failed": False}


class TestLoopResolved(unittest.TestCase):
    def test_shipped_rows_pass_the_validator(self):
        self.assertEqual(rowcheck.check_transitions(RULES, "transitions.json"), [])

    def test_one_row_with_the_resolver_roles(self):
        rows = [r for r in RULES["rows"] if r["event"] == "LOOP_RESOLVED"]
        self.assertEqual([(r["from"], r["when"], r["ctx"]) for r in rows], [(list(ESCALATING), {"actor": RESOLVERS}, {"work": "escalated"})])
        self.assertTrue(set(RESOLVERS) <= set(roles.LEDGER_ROLES))

    def test_resolver_role_clears_and_state_is_unchanged(self):
        for st in ESCALATING:
            for who in RESOLVERS:
                with self.subTest(state=st, who=who):
                    got = decider.decide(at(st), {"type": "LOOP_RESOLVED", "actor": who})
                    self.assertTrue(got["ok"], got)
                    self.assertEqual((got["state"]["state"], got["state"]["work"]), (st, "active"))

    def test_other_role_refused_and_stored_state_kept(self):
        for who in OTHERS:
            with self.subTest(who=who):
                got = decider.decide(at("2"), {"type": "LOOP_RESOLVED", "actor": who})
                self.assertFalse(got["ok"])
                self.assertIn("no row for state", got["refused"])
                self.assertEqual(got["state"], at("2"))
        self.assertFalse(decider.decide(at("2"), {"type": "LOOP_RESOLVED"})["ok"])      # no actor at all

    def test_not_escalated_is_refused_even_for_a_resolver(self):
        for work in ("active", "hold"):
            got = decider.decide(at("2", work), {"type": "LOOP_RESOLVED", "actor": "Jarvis"})
            self.assertFalse(got["ok"], work)
            self.assertEqual(got["state"], at("2", work))

    def test_escalation_then_resolution_round_trip(self):
        s = decider.decide(at("2", "active"), {"type": "BUILD_ROUND_LIMIT_HIT"})["state"]
        self.assertEqual(s["work"], "escalated")
        s = decider.decide(s, {"type": "LOOP_RESOLVED", "actor": "Wanda"})["state"]
        self.assertEqual((s["state"], s["work"]), ("2", "active"))


if __name__ == "__main__":
    unittest.main()
