"""Row 1940 (V7 follow-up): the pickup compares the claim lead with the KV row `owner` for a stage-1 ticket that is not stopped. Plain dict rows, a recording mover and a recording Dum-E client: no live KV, no GitHub."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import kv_pickup_plan  # noqa: E402
from tests.test_pickup_path_stopped_lead import go, row  # noqa: E402

NC = "NOT CHECKED: the KV row has no owner, the claim lead was not compared"


def skip_line(lead, owner):
    return "claim lead %s is not the KV row owner %s" % (lead, owner)


class Gate(unittest.TestCase):
    def test_claim_lead_equal_to_row_owner_is_picked(self):
        out, moves, orders = go({"7": row(1, owner="L1")}, ["7"], {"7": ["L1"]}, "go")
        self.assertEqual((out["rows"][0]["action"], moves, orders), ("pick", [("7", 2)], ["refs/heads/row-7"]))

    def test_claim_lead_other_than_row_owner_is_skipped_and_writes_nothing(self):
        out, moves, orders = go({"7": row(1, owner="L2")}, ["7"], {"7": ["L1"]}, "go")
        r = out["rows"][0]
        self.assertEqual((r["action"], r["skipped"]), ("skip", skip_line("L1", "L2")))
        self.assertEqual((moves, orders, "note" in r), ([], [], False))

    def test_compare_ignores_case_and_outer_spaces(self):
        for owner in ("l1", "L1 ", " L1"):
            with self.subTest(owner=owner):
                out, moves, _ = go({"7": row(1, owner=owner)}, ["7"], {"7": ["L1"]}, "go")
                self.assertEqual((out["rows"][0]["action"], moves), ("pick", [("7", 2)]))
        out, moves, _ = go({"7": row(1, owner="L10")}, ["7"], {"7": ["L1"]}, "go")
        self.assertEqual((out["rows"][0]["skipped"], moves), (skip_line("L1", "L10"), []))

    def test_a_row_without_owner_is_picked_with_a_not_checked_line(self):
        for more in ({}, {"owner": None}, {"owner": ""}, {"owner": "  "}):
            with self.subTest(more=more):
                out, moves, _ = go({"7": row(1, **more), "8": row(1, owner="L1")}, ["7", "8"], {"7": ["L1"], "8": ["L1"]}, "go", limit=2)
                r7, r8 = out["rows"]
                self.assertEqual(r7["action"], "pick")
                self.assertIn(NC, r7["not_checked"])
                self.assertNotIn(NC, r8.get("not_checked") or [])

    def test_mismatch_uses_no_slot_and_next_ticket_is_picked(self):
        out, moves, _ = go({"7": row(1, owner="L2"), "8": row(1, owner="L1")}, ["7", "8"], {"7": ["L1"], "8": ["L1"]}, "go", limit=1)
        self.assertEqual([r["action"] for r in out["rows"]], ["skip", "pick"])
        self.assertEqual(moves, [("8", 2)])


class Pure(unittest.TestCase):
    def test_owner_gate_values(self):
        g = kv_pickup_plan.owner_gate
        self.assertIsNone(g({"owner": "L1"}, ["L1"]))
        self.assertEqual(g({"owner": "L2"}, ["L1"]), {"line": skip_line("L1", "L2"), "allow": False})
        self.assertEqual(g({}, ["L1"]), {"line": NC, "allow": True})
        self.assertIsNone(g({"owner": "L2"}, None))
        self.assertIsNone(g({"owner": "L2"}, ["L1", "L3"]))

    def test_gate_reads_only(self):
        class Frozen(dict):
            def __setitem__(self, k, v):
                raise AssertionError("write")
            __delitem__ = update = pop = popitem = clear = setdefault = __setitem__
        g = kv_pickup_plan.owner_gate
        self.assertIsNone(g(Frozen(owner="L1"), ["L1"]))
        self.assertEqual(g(Frozen(owner="L2"), ["L1"]), {"line": skip_line("L1", "L2"), "allow": False})
        self.assertEqual(g(Frozen(), ["L1"])["allow"], True)
        out, moves, _ = go({"7": row(1, owner="L1")}, ["7"], {"7": ["L1"]}, "go")
        self.assertNotIn("owner", out["rows"][0]["moved"])


if __name__ == "__main__":
    unittest.main()
