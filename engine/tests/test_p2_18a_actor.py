"""P2-18a-2: the `actor` condition on the signer rows (old EVENT_SIGNERS and gate signed_by_roles, mapped to ledger roles) and the PICKUP_REQUESTED row.
Run: cd engine && python3 -m unittest tests.test_p2_18a_actor
Mapping (docs/p2-18-old-to-new-mapping.md, role vocabulary): the old delegate word maps to the delegate role and the old owner word to the owner role of the ledger.
Mapped events: HOLD / SET_HOLD (HOLD_SET), RESUME / CLEAR_HOLD (HOLD_RELEASED), BUILDER_ASSIGNED / BUILDER_RELEASED (BUILD_REASSIGNED), pickup (PICKUP_REQUESTED).
Not mapped: events the engine, the sweep, CI or the collector write themselves (QA_PASSED, BUILD_*_CHECKED, PR_REVERTED, MERGED ...): a refusal there would stop the live feed."""
import json
import unittest
from pathlib import Path

from bifrost import cli, decider, rowcheck

REPO = Path(__file__).resolve().parents[2]
RULES = json.loads((REPO / "rules" / "transitions.json").read_text())
ROWS = {r["id"]: r for r in RULES["rows"]}
DELEGATE_OR_OWNER = ["Jarvis", "Alan"]
WRONG = ("Builder", "Reader", "Engine", "Dum-E", "CI", "Sweep", "")


def at(state, work="active"):
    return {"state": state, "work": work, "done_check_failed": False}


class TestActorRows(unittest.TestCase):
    def refused(self, state, ev, who):
        got = decider.decide(state, dict(ev, actor=who))
        self.assertFalse(got["ok"], (ev, who))
        self.assertIn("no row for state", got["refused"])
        if state is not None:
            self.assertEqual(got["state"], state)

    def test_shipped_rows_pass_the_validator(self):
        self.assertEqual(rowcheck.check_transitions(RULES, "transitions.json"), [])

    def test_hold_set_wrong_role_refused(self):
        for who in WRONG:
            with self.subTest(who=who):
                self.refused(at("2"), {"type": "HOLD_SET"}, who)
        self.assertFalse(decider.decide(at("2"), {"type": "HOLD_SET"})["ok"])      # no actor at all

    def test_hold_set_right_role_accepted(self):
        for who in DELEGATE_OR_OWNER:
            with self.subTest(who=who):
                got = decider.decide(at("2"), {"type": "HOLD_SET", "actor": who})
                self.assertEqual((got["ok"], got["row"], got["state"]["state"], got["state"]["work"]), (True, "T35", "2", "hold"))

    def test_hold_released_wrong_role_refused(self):
        for who in WRONG:
            with self.subTest(who=who):
                self.refused(at("2", "hold"), {"type": "HOLD_RELEASED"}, who)

    def test_hold_released_right_role_accepted(self):
        for who in DELEGATE_OR_OWNER:
            with self.subTest(who=who):
                got = decider.decide(at("2", "hold"), {"type": "HOLD_RELEASED", "actor": who})
                self.assertEqual((got["ok"], got["row"], got["state"]["work"]), (True, "T36", "active"))

    def test_build_reassigned_wrong_role_refused(self):
        for who in WRONG + ("Alan",):
            with self.subTest(who=who):
                self.refused(at("2"), {"type": "BUILD_REASSIGNED"}, who)

    def test_build_reassigned_right_role_accepted(self):
        got = decider.decide(at("2"), {"type": "BUILD_REASSIGNED", "actor": "Jarvis"})
        self.assertEqual((got["ok"], got["row"], got["state"]["state"]), (True, "T08", "2"))

    def test_pickup_requested_wrong_role_refused(self):
        for who in WRONG + ("Wanda", "owner"):
            with self.subTest(who=who):
                self.refused(at("1"), {"type": "PICKUP_REQUESTED"}, who)
        self.assertFalse(decider.decide(at("1"), {"type": "PICKUP_REQUESTED"})["ok"])

    def test_pickup_requested_moves_the_ticket_as_the_design_says(self):
        """Design Stage 1: the pickup starts the entry check; the ticket stays in 1 until BUILD_ENTRY_CHECKED passes, then it is in 2."""
        for who in DELEGATE_OR_OWNER:
            with self.subTest(who=who):
                got = decider.decide(at("1"), {"type": "PICKUP_REQUESTED", "actor": who})
                self.assertEqual((got["ok"], got["row"], got["state"]["state"]), (True, "T38", "1"))
                after = decider.decide(got["state"], {"type": "BUILD_ENTRY_CHECKED", "result": "pass"})
                self.assertEqual((after["ok"], after["state"]["state"]), (True, "2"))

    def test_pickup_requested_only_in_stage_1(self):
        for s in ("none", "0", "2", "3", "4", "4R", "5", "6", "REV"):
            with self.subTest(state=s):
                self.refused(None if s == "none" else at(s), {"type": "PICKUP_REQUESTED"}, "Alan")

    def test_pickup_row_is_one_row_with_both_signers(self):
        rows = [r for r in RULES["rows"] if r["event"] == "PICKUP_REQUESTED"]
        self.assertEqual([(r["id"], r["from"], r["when"]) for r in rows], [("T38", ["1"], {"actor": DELEGATE_OR_OWNER})])

    def test_cli_pickup_reaches_the_row_with_the_ledger_role(self):
        for argv, role in ((("--by", "owner"), "Alan"), (("--by", "delegate", "--quote", "the owner 23:40: go"), "Jarvis")):
            with self.subTest(by=argv[1]):
                lines = []
                code = cli.main(["pickup", "1700", "--stage", "1", *argv], out=lines.append)
                self.assertEqual(code, 0, lines)
                self.assertIn("row T38", "\n".join(lines))
        ev = decider.ledger_pickup_event("owner")
        self.assertEqual((ev["type"], ev["actor"]), ("PICKUP_REQUESTED", "Alan"))
        ev = decider.ledger_pickup_event("delegate", "delegate", "the owner 23:40: go")
        self.assertEqual((ev["actor"], ev["relay_by"]), ("Jarvis", "delegate"))

    def test_rows_without_a_signer_stay_open(self):
        for rid in ("T01", "T07", "T17", "T26", "T27", "T29", "T34"):
            with self.subTest(row=rid):
                self.assertNotIn("actor", ROWS[rid]["when"])

    def test_every_mapped_event_has_its_actor_list(self):
        want = {"T08": ["Jarvis"], "T35": DELEGATE_OR_OWNER, "T36": DELEGATE_OR_OWNER, "T38": DELEGATE_OR_OWNER}
        for rid, who in want.items():
            with self.subTest(row=rid):
                self.assertEqual(ROWS[rid]["when"].get("actor"), who)


if __name__ == "__main__":
    unittest.main()
