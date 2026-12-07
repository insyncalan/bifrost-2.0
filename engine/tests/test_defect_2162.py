"""Row 2162 (Bifrost 2.0 defect): a claim owner that is blank, or not exactly one known lead name, is never picked and never gets a builder order.
Pick side: kv_pickup_plan.owner_gate through pickup_path.kv_run (plain dict rows, a recording mover and client). Order side: pickup_tick_run.signal_builders with a recording sender and a tower lead registry file (--builders, the JSON list builder_assign_tick reads).
No live KV, no GitHub, no tower."""
import json
import os
import subprocess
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
        s = self.run_with(["Parker"], builders=False)      # no registry given: the shape check alone
        self.assertEqual([x[0] for x in s.sent], ["Parker"])
        self.write("builders.json", "{not json")      # a registry that cannot be read: nothing is sent
        s = self.run_with(["Parker"])
        self.assertEqual(s.sent, [])
        self.assertTrue(self.orders()[0].startswith("NOT CHECKED: builder order not sent"), self.orders())

    def test_a_known_lead_claim_still_picks_and_sends(self):
        s = self.run_with(["Parker"])
        self.assertEqual([x[0] for x in s.sent], ["Parker"])
        self.assertEqual(self.orders(), ["SENT builder order for row 2123 to Parker"])


class Scope(unittest.TestCase):
    def test_the_fix_touches_only_the_named_tools(self):
        base = os.environ.get("BIFROST_2162_BASE", "origin/main")
        r = subprocess.run(["git", "diff", "--name-only", base, "HEAD"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            return      # not checked: no git base here (a checkout without origin/main)
        changed = [x for x in r.stdout.split("\n") if x]
        allowed = {"engine/bifrost/kv_pickup_plan.py", "tools/pickup_tick_run.py", "engine/tests/test_defect_2162.py", "engine/tests/pins/frozen_shas.json", "engine/tests/test_g11_pickup_owner_type.py"}
        self.assertEqual([x for x in changed if x not in allowed], [])


if __name__ == "__main__":
    unittest.main()
