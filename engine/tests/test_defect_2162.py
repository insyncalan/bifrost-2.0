"""Row 2162 (Bifrost 2.0 defect): a claim owner that is blank, or not exactly one known lead name, is never picked and never gets a builder order.
Pick side: kv_pickup_plan.owner_gate through pickup_path.kv_run (plain dict rows, a recording mover and client). Order side: pickup_tick_run.signal_builders with a recording sender and a tower lead registry file (--builders, the JSON list builder_assign_tick reads).
No live KV, no GitHub, no tower."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_pickup_plan  # noqa: E402
from tests.test_pickup_builder_signal import HEAD, NOW, Base, Sender, moved_row  # noqa: E402
from tests.test_pickup_path_stopped_lead import go, row  # noqa: E402

LEADS = ["Cap", "Banner", "Stark", "Parker"]


class Pick(unittest.TestCase):
    def test_a_blank_or_unknown_claim_is_not_picked(self):
        for claim in ([""], [" "], ["a b"], [" Cap"], ["Cap\n"]):      # blank, space, inner or outer whitespace, control character
            for kw in ({}, {"owner": None}, {"owner": ""}, {"owner": "Cap"}):
                with self.subTest(claim=claim, kw=kw):
                    out, moves, orders = go({"7": row(1, **kw)}, ["7"], {"7": claim}, "go")
                    r = out["rows"][0]
                    self.assertEqual((r["action"], moves, orders), ("skip", [], []))
                    self.assertIn("NOT CHECKED", r["skipped"])

    def test_owner_gate_refuses_a_blank_lead(self):
        g = kv_pickup_plan.owner_gate
        for kv_owner in (None, ""):
            for claim in ([""], [" "]):
                with self.subTest(kv_owner=kv_owner, claim=claim):
                    self.assertEqual(g({"owner": kv_owner}, claim), {"line": kv_pickup_plan.NC_OWNER_TYPE, "allow": False})

    def test_a_known_lead_claim_still_picks_and_sends(self):
        out, moves, orders = go({"7": row(1, owner="Cap")}, ["7"], {"7": ["Cap"]}, "go")
        self.assertEqual((out["rows"][0]["action"], moves, orders), ("pick", [("7", 2)], ["refs/heads/row-7"]))
        self.assertIsNone(kv_pickup_plan.owner_gate({"owner": "Cap"}, ["Cap"]))
        self.assertIsNone(kv_pickup_plan.owner_gate({"owner": "Cap"}, None))      # no claim read: the entry check owns it

    def test_zero_width_and_dash_names_are_not_one_name(self):      # second read, finding 3
        s = kv_pickup_plan.single_name
        for bad in ("\u200b", "a\u200bb", "\ufeff", "--help", "-x", "x" * 65):
            with self.subTest(bad=bad):
                self.assertFalse(s(bad))
                self.assertEqual(kv_pickup_plan.owner_gate({"owner": None}, [bad]), {"line": kv_pickup_plan.NC_OWNER_TYPE, "allow": False})
        for good in ("Cap", "Banner", "x" * 64):
            self.assertTrue(s(good))

    def test_zero_width_and_dash_claims_are_not_picked(self):      # second read, findings 3 and 5
        for claim in (["\u200b"], ["--help"], ["a\u200bb"]):
            for kw in ({"owner": None}, {"owner": ""}):
                with self.subTest(claim=claim, kw=kw):
                    out, moves, orders = go({"7": row(1, **kw)}, ["7"], {"7": claim}, "go")
                    self.assertEqual((out["rows"][0]["action"], moves, orders), ("skip", [], []))
                    self.assertIn("NOT CHECKED", out["rows"][0]["skipped"])

    def test_two_unequal_claim_entries_are_not_picked(self):      # second read, finding 6
        out, moves, orders = go({"7": row(1, owner=None)}, ["7"], {"7": ["Cap", "Cap "]}, "go")
        self.assertEqual((out["rows"][0]["action"], moves, orders), ("skip", [], []))


class Order(Base):
    def setUp(self):
        super().setUp()
        self.builders = self.write("builders.json", LEADS)
        self.extra = []

    def run_with(self, claim, builders=True):
        self.write("claims.json", {"2123": claim})
        self.out.clear()
        s = Sender()
        self.extra = ["--builders", self.builders] if builders else []
        self.run_tool([moved_row()], apply=True, notify=s)
        return s

    def run_tool(self, rows, apply=False, notify=None, claims=True):
        import pickup_tick_run
        doc = json.dumps({"head": HEAD, "rows": rows})
        a = ["--state-dir", self.state, "--checkout", "/x/co", "--queue", self.queue, "--quote", "pickup, as relayed", "--repos", self.repos, "--heads", self.heads, "--titles", self.titles, "--claims", self.claims] + self.extra
        if apply:
            self.seed_clean()
            a.append("--apply")
        return pickup_tick_run.main(a, run=lambda argv, timeout, env: (0, doc), now=NOW, out=self.out.append, notify=notify)

    def test_a_blank_or_unknown_claim_is_not_picked(self):      # the order side of AP1: no order for the five shapes
        for claim in ([""], [" "], ["Nobody"], ["a b"], ["--help"]):
            with self.subTest(claim=claim):
                s = self.run_with(claim)
                self.assertEqual(s.sent, [])
                self.assertEqual(len(self.orders()), 1)
                self.assertTrue(self.orders()[0].startswith(("NOT CHECKED", "NOT SENT")), self.orders())

    def test_signal_builders_never_sends_to_an_unknown_name(self):
        for claim in (["Nobody"], ["Cap\nBanner"], [" Parker "]):      # unknown name, control character, spaces around a known name (not trimmed into a send)
            with self.subTest(claim=claim):
                s = self.run_with(claim)
                self.assertEqual(s.sent, [])
                self.assertEqual(self.orders(), ["NOT CHECKED: builder order not sent for row 2123 (claim owner is not one known lead name)"])
        s = self.run_with(["Parker"], builders=False)      # no registry given: nothing is sent (second read, finding 2)
        self.assertEqual(s.sent, [])
        self.write("builders.json", "{not json")      # a registry that cannot be read: nothing is sent
        s = self.run_with(["Parker"])
        self.assertEqual(s.sent, [])
        self.assertTrue(self.orders()[0].startswith("NOT CHECKED: builder order not sent"), self.orders())

    def test_a_known_lead_claim_still_picks_and_sends(self):
        s = self.run_with(["Parker"])
        self.assertEqual([x[0] for x in s.sent], ["Parker"])
        self.assertEqual(self.orders(), ["SENT builder order for row 2123 to Parker"])

    def test_no_builders_file_sends_nothing(self):      # second read, finding 2: no registry = NOT CHECKED, never an open send
        for claim in (["Nobody"], ["--help"], ["Parker"], ["Cap\u200b"], ["\u200b"], ["\u0421ap"]):
            with self.subTest(claim=claim):
                s = self.run_with(claim, builders=False)
                self.assertEqual(s.sent, [])
                self.assertEqual(self.orders(), ["NOT CHECKED: builder order not sent for row 2123 (no --builders lead registry given)"])

    def test_zero_width_and_homoglyph_names_are_refused_with_the_registry(self):      # second read, finding 3
        for claim in (["Cap\u200b"], ["\u200b"], ["\ufeff"], ["\u0421ap"], ["--help"], ["x" * 65]):
            with self.subTest(claim=claim):
                s = self.run_with(claim)
                self.assertEqual(s.sent, [])
                self.assertEqual(self.orders(), ["NOT CHECKED: builder order not sent for row 2123 (claim owner is not one known lead name)"])

    def test_registry_entry_with_space_or_dash_is_ignored(self):      # second read, finding 7
        self.write("builders.json", ["--help", "", "a b", "Cap"])
        for claim in (["--help"], ["a b"]):
            with self.subTest(claim=claim):
                self.assertEqual(self.run_with(claim).sent, [])
        self.assertEqual([x[0] for x in self.run_with(["Cap"]).sent], ["Cap"])
        self.write("builders.json", ["--help", "a b"])      # nothing usable left: one NOT CHECKED line, nothing sent
        s = self.run_with(["Cap"])
        self.assertEqual(s.sent, [])
        self.assertTrue(self.orders()[0].startswith("NOT CHECKED: builder order not sent"), self.orders())


class AsciiNames(unittest.TestCase):      # third read, finding 3: a look-alike or dash name is not one name
    BAD = ["\u0421ap", "Cap\u2013", "C\u0430p", "\u2010Cap", "Cap\u00ad", "\uff23ap"]

    def test_the_shape_rule_is_ascii_only_in_both_places(self):
        import pickup_tick_run
        for f in (kv_pickup_plan.single_name, pickup_tick_run.single_name):
            for n in self.BAD:
                with self.subTest(f=f.__module__, n=n):
                    self.assertFalse(f(n))
            for n in ("Cap", "L1", "Team-Cap_2", "a" * 64):
                with self.subTest(f=f.__module__, n=n):
                    self.assertTrue(f(n))

    def test_a_look_alike_claim_that_matches_itself_is_not_picked(self):
        for n in self.BAD:
            with self.subTest(n=n):
                self.assertEqual(kv_pickup_plan.owner_gate({"owner": n}, [n]), {"line": kv_pickup_plan.NC_OWNER_TYPE, "allow": False})


if __name__ == "__main__":
    unittest.main()
