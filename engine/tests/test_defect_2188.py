"""Row 2188 (Bifrost defect): a blank or duplicate claim, a stopped row re-entered by a lead that is not its owner, and a claim lead that is not on the roster.
Plain dict rows, a recording mover and a recording Dum-E client (the harness of test_pickup_path_stopped_lead): no live KV, no GitHub, no network."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402
from bifrost import kv_pickup_plan as kp  # noqa: E402
from tests.test_pickup_path_stopped_lead import STOP, go, row  # noqa: E402
from tests.test_pickup_inputs import Src  # noqa: E402
from tests.test_pickup_builder_signal import HEAD, NOW, Base, Sender, moved_row  # noqa: E402

NC_OWNER = "NOT CHECKED: the KV row has no owner, the claim lead was not compared"


def one(rows, claims, caller="cap"):
    out, moves, orders = go(rows, ["7"], {"7": claims}, caller)
    return out["rows"][0], moves, orders


class Defect2188(Base):
    def run_with(self, claim, builders=("cap", "banner")):
        self.write("claims.json", {"2123": claim})
        self.builders = self.write("builders.json", list(builders))
        self.out.clear()
        s = Sender()
        import pickup_tick_run
        doc = json.dumps({"head": HEAD, "rows": [moved_row()]})
        a = ["--state-dir", self.state, "--checkout", "/x/co", "--queue", self.queue, "--quote", "pickup, as relayed", "--repos", self.repos, "--heads", self.heads, "--titles", self.titles, "--claims", self.claims, "--builders", self.builders]
        self.seed_clean()
        pickup_tick_run.main(a + ["--apply"], run=lambda argv, timeout, env: (0, doc), now=NOW, out=self.out.append, notify=s)
        return s

    def test_a_blank_or_duplicate_claim_is_skipped_not_checked(self):
        for owner in ("cap", None, "Mallory"):
            for claim in ([" "], [""], ["cap", "cap"], [None], [5], [True]):
                with self.subTest(owner=owner, claim=claim):
                    kw = {} if owner is None else {"owner": owner}
                    r, moves, orders = one({"7": row(1, **kw)}, claim)
                    self.assertEqual(r["action"], "skip")
                    if claim[0] in (" ", "") or len(claim) == 2:      # [None], [5], [True] keep the entry check's own skip line
                        self.assertIn("NOT CHECKED", r["skipped"])
                    self.assertEqual((moves, orders), ([], []))
        # the same three shapes with a stopped row
        for claim in ([" "], [""], ["cap", "cap"]):
            with self.subTest(stopped=claim):
                r, moves, orders = one({"7": row(1, stopped=STOP, owner="cap")}, claim)
                self.assertEqual((r["action"], moves, orders), ("skip", [], []))
                self.assertIn("NOT CHECKED", r["skipped"])
        # the claims-map reader: a blank value is refused with ONE note and is never a lead
        for blank in ("", "   "):
            with self.subTest(map=blank):
                files, notes = pi.build(["10"], {"10": blank}, Src(), {"bifrost": "/x", "clark": "/x"})
                self.assertEqual(len([n for n in notes if "NOT CHECKED" in n and "claims map" in n and "10" in n]), 1)
                self.assertNotIn("cap", files["claims"]["10"])
                self.assertFalse(any(isinstance(o, str) and o.strip() for o in files["claims"]["10"]))

    def test_one_function_counts_the_claim_list(self):
        self.assertTrue(callable(getattr(kp, "claim_count", None)))
        for owners, n in ((["cap"], 1), (["cap", "cap"], 2), ([], 0), (["cap", "banner"], 2), ([" "], 1), (None, None), ("cap", None)):
            with self.subTest(owners=owners):
                self.assertEqual(kp.claim_count(owners), n)
        # claim_lead, the owner gate and the stopped gate all read a list of two as not one lead
        self.assertIsNone(kp.claim_lead(["cap", "cap"]))
        self.assertEqual(kp.claim_lead(["cap"]), "cap")
        self.assertFalse(kp.owner_gate({"owner": "cap"}, ["cap", "cap"])["allow"])
        self.assertFalse(kp.stopped_gate(dict(row(1, stopped=STOP, owner="cap")), ["cap", "cap"], "cap")["allow"])

    def test_a_stopped_row_is_re_entered_only_by_its_owner(self):
        got = {}
        for label, kw in (("other", {"owner": "Mallory"}), ("none", {}), ("same", {"owner": "Cap"})):
            r, moves, orders = one({"7": row(1, stopped=STOP, **kw)}, ["cap"])
            got[label] = (r["action"], moves, orders, r.get("skipped"))
        self.assertEqual([got[k][0] for k in ("other", "none", "same")], ["skip", "skip", "pick"])
        for k in ("other", "none"):
            self.assertEqual((got[k][1], got[k][2]), ([], []))
            self.assertIn("NOT CHECKED", got[k][3])
        self.assertIn("Mallory", got["other"][3])
        self.assertEqual((got["same"][1], got["same"][2]), ([("7", 2)], ["refs/heads/row-7"]))
        # a caller that is not the lead is still refused, as before
        r, moves, _ = one({"7": row(1, stopped=STOP, owner="cap")}, ["cap"], caller="banner")
        self.assertEqual((r["action"], moves), ("skip", []))

    def test_the_claim_lead_must_be_on_the_roster(self):
        self.assertEqual(kp.ROSTER, ("cap", "banner", "stark", "parker", "wanda"))
        r, moves, orders = one({"7": row(1, owner="Mallory")}, ["Mallory"])
        self.assertEqual((r["action"], moves, orders), ("skip", [], []))
        self.assertIn("NOT CHECKED", r["skipped"])
        r, moves, orders = one({"7": row(1)}, ["Mallory"])      # owner None does not let a foreign name through
        self.assertEqual((r["action"], moves, orders), ("skip", [], []))
        for name in ("cap", "banner", "stark", "parker", "wanda", "CAP", "Stark"):
            with self.subTest(name=name):
                r, moves, _ = one({"7": row(1, owner=name)}, [name])
                self.assertEqual((r["action"], moves), ("pick", [("7", 2)]))
        # the reader writes the lower-case roster name, so the order goes to the lower-case name
        files, notes = pi.build(["10"], {"10": "Cap"}, Src(), {"bifrost": "/x", "clark": "/x"})
        self.assertEqual(files["claims"]["10"], ["cap"])

    def test_the_documented_owner_none_pick_is_unchanged(self):
        out, moves, orders = go({"7": row(1), "8": row(1, owner="cap")}, ["7", "8"], {"7": ["cap"], "8": ["cap"]}, "go", limit=2)
        r7, r8 = out["rows"]
        self.assertEqual((r7["action"], r8["action"]), ("pick", "pick"))
        self.assertIn(NC_OWNER, r7["not_checked"])
        self.assertNotIn(NC_OWNER, r8.get("not_checked") or [])
        self.assertEqual(moves, [("7", 2), ("8", 2)])

    def test_a_claim_list_of_unhashable_entries_is_not_checked_never_a_traceback(self):
        """READ 1128 (Hawkeye): owner_gate({'owner':'cap'}, [['cap'], ['cap']]) raised TypeError (unhashable) before the entry types were checked."""
        for owners in ([["cap"], ["cap"]], [{"a": 1}, {"a": 1}], ["cap", ["x"]], [["cap"], "cap"], [None, None], [1, 1]):
            got = kp.owner_gate({"owner": "cap"}, owners)
            self.assertEqual(got, {"line": kp.NC_OWNER_TYPE, "allow": False}, owners)
        self.assertEqual(kp.owner_gate({"owner": "cap"}, ["cap", "cap"]), {"line": kp.NC_CLAIM_COUNT, "allow": False})   # control: the same text twice is still the count refusal

    def test_claim_count_and_signal_builders_agree_on_one_lead(self):
        """AP2 by equivalence. NAMED LIMIT: signal_builders (pinned tools/pickup_tick_run.py) does not call claim_count; it counts len(own) == 1."""
        for claim in (["cap"], ["cap", "cap"], [" "], [""], [], ["cap", "banner"], "cap", None, 5):
            with self.subTest(claim=claim):
                s = self.run_with(claim)
                one_lead = kp.claim_lead(claim) is not None
                self.assertEqual(len(s.sent) == 1, one_lead)
                self.assertEqual(kp.claim_count(claim) == 1 and kp.owner_name(claim[0]) is not None if isinstance(claim, list) and claim else False, one_lead)

    def test_a_hand_made_upper_case_claim_goes_as_written_and_a_foreign_claim_sends_no_order(self):
        """NAMED LIMIT (row 2188, PM ruling 2 item 4): the gate accepts a hand-made claim ['CAP'] and the order goes as written ('CAP'), because the sender is the pinned tools/pickup_tick_run.py (the registry lists the name as written); only pickup_inputs, the real path, writes the lower-case name. A Mallory claim sends no order."""
        r, moves, orders = one({"7": row(1, owner="cap")}, ["CAP"])
        self.assertEqual((r["action"], moves), ("pick", [("7", 2)]))
        self.assertEqual(orders, ["refs/heads/row-7"])
        s = self.run_with(["CAP"], builders=["CAP"])
        self.assertEqual([x[0] for x in s.sent], ["CAP"])
        r, moves, orders = one({"7": row(1, owner="Mallory")}, ["Mallory"])
        self.assertEqual((r["action"], moves, orders), ("skip", [], []))
        s = self.run_with(["Mallory"], builders=["cap", "banner", "stark", "parker", "wanda"])
        self.assertEqual(s.sent, [])


if __name__ == "__main__":
    unittest.main()
