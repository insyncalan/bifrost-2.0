"""P6-04 gap tests: the QA read is required only for M or L or a risk other than none (declared or computed). The first tests pin S/none (no read), a computed size
raise, an html change on a ticket declared none and a declared M. They leave open: a declared risk other than none on an S ticket, each risk kind, the by_eye rule,
a declared size above the computed one, no RISK_RAISED when nothing is raised, the started checks that follow the read, and the refusal texts. Real rules file."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A = "a" * 40


class ReadRequired(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa

    def entry(self, size, risk, lines=10, paths=("src/calc.py",), head=A):
        return self.qa.entry("1712", {"size": size, "risk": risk}, self.qa.computed(lines, list(paths)), head=head, ts=T0)

    def test_a_declared_risk_other_than_none_on_an_s_ticket_needs_the_read_and_is_not_raised(self):
        for risk in ("data", "security"):
            got = self.entry("S", risk)
            self.assertEqual((got["size"], got["risk"], got["raised"], got["required"]["read"], got["required"]["by_eye"]), ("S", [risk], False, True, False), risk)

    def test_a_declared_visible_ui_on_an_s_ticket_needs_the_read_and_by_eye_without_a_raise(self):
        got = self.entry("S", "visible UI")
        self.assertEqual((got["risk"], got["raised"], got["required"]["read"], got["required"]["by_eye"]), (["visible UI"], False, True, True))

    def test_the_risk_list_of_the_rules_is_none_first_then_the_three_kinds(self):
        self.assertEqual(self.qa.load()["risks"], ["none", "visible UI", "data", "security"])

    def test_a_computed_risk_that_matches_the_declared_one_is_not_a_raise_but_still_needs_the_read(self):
        got = self.entry("S", "data", paths=("engine/bifrost/db.py",))
        self.assertEqual((got["raised"], got["risk"], got["required"]["read"]), (False, ["data"], True))
        self.assertEqual([e["event"]["kind"] for e in got["envelopes"]].count("RISK_RAISED"), 0)

    def test_a_computed_risk_beside_a_declared_one_is_raised_and_lists_both_sorted(self):
        got = self.entry("S", "data", paths=("src/auth/login.py",))
        self.assertEqual((got["raised"], got["risk"], got["required"]["read"], got["required"]["by_eye"]), (True, ["data", "security"], True, True))

    def test_a_declared_size_above_the_computed_one_stays_and_is_not_raised(self):
        got = self.entry("L", "none", lines=3)
        self.assertEqual((got["size"], got["raised"], got["required"]["read"], got["required"]["by_eye"]), ("L", False, True, False))

    def test_an_s_none_ticket_at_the_band_edge_needs_no_read_and_one_line_over_needs_it(self):
        edge = self.qa.load()["size"]["S"]
        self.assertEqual(self.entry("S", "none", lines=edge)["required"]["read"], False)
        over = self.entry("S", "none", lines=edge + 1)
        self.assertEqual((over["size"], over["raised"], over["required"]["read"]), ("M", True, True))

    def test_an_s_none_ticket_with_no_raise_has_no_read_started_and_no_risk_raised(self):
        got = self.entry("S", "none")
        checks = [e["event"]["check"] for e in got["envelopes"] if e["event"]["kind"] == "QA_CHECK_STARTED"]
        self.assertNotIn("read", checks)
        self.assertNotIn("by_eye", checks)
        self.assertNotIn("RISK_RAISED", [e["event"]["kind"] for e in got["envelopes"]])
        self.assertEqual(got["required"], {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False})

    def test_when_the_read_is_required_a_blocking_read_start_is_in_the_envelopes_on_that_head(self):
        got = self.entry("S", "security")
        starts = {e["event"]["check"]: e for e in got["envelopes"] if e["event"]["kind"] == "QA_CHECK_STARTED"}
        self.assertTrue(starts["read"]["event"]["blocking"])
        self.assertEqual((starts["read"]["head"], starts["read"]["source_id"]), (A, "1712:start:read:" + A))
        self.assertNotIn("by_eye", starts)

    def test_the_risk_raised_envelope_is_exactly_this_with_the_source_id_the_size_and_the_declared_fields(self):
        edge = self.qa.load()["size"]["S"]
        got = self.entry("S", "data", lines=edge + 1, paths=("src/auth/login.py",))
        self.assertEqual(len(got["envelopes"]) > 0 and got["envelopes"][0], {
            "ticket": "1712", "source": "qa", "source_id": "1712:risk:" + A, "head": A, "actor": "engine", "role": "Engine", "ts": T0,
            "event": {"kind": "RISK_RAISED", "declared": {"size": "S", "risk": "data"}, "computed": {"size": "M", "lines": edge + 1, "risk": ["security"]},
                      "size": "M", "risk": ["data", "security"]}})
        self.assertEqual(got["envelopes"][0]["source_id"], "1712:risk:" + "a" * 40)

    def test_the_refusals_name_the_declared_size_and_risk_and_the_head(self):
        with self.assertRaises(ValueError) as c:
            self.entry("S", "legal")
        self.assertEqual(str(c.exception), "the ticket declares no size or risk from the lists: 'S', 'legal'")
        with self.assertRaises(ValueError) as c:
            self.entry("XL", "none")
        self.assertEqual(str(c.exception), "the ticket declares no size or risk from the lists: 'XL', 'none'")
        with self.assertRaises(ValueError) as c:
            self.entry("S", "none", head="abc")
        self.assertEqual(str(c.exception), "the head is not a full sha")


if __name__ == "__main__":
    unittest.main()
