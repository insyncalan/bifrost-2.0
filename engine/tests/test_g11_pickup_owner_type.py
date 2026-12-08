"""Row 2055 (Bifrost 2.0, G11): the pickup owner gate treats only None, a missing key and a blank text as `no owner`; any other non-text owner is skipped with no write and one NOT CHECKED line `owner is not a name`; a claim owner list holding a non-text entry never picks. Plain dict rows, a recording mover and a recording Dum-E client."""
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import kv_pickup_plan  # noqa: E402
from tests.test_pickup_path_stopped_lead import go, row  # noqa: E402

NC_NAME = "owner is not a name"
NC_NO_OWNER = "NOT CHECKED: the KV row has no owner, the claim lead was not compared"


def old_gate(row, owners):
    """The rule of main for a text owner or a readable claim, copied as the reference."""
    lead = kv_pickup_plan.claim_lead(owners)
    if lead is None:
        return {"line": kv_pickup_plan.NC_CLAIM_COUNT, "allow": False} if isinstance(owners, list) and len(owners) > 1 and len(set(owners)) == 1 else None      # row 2188: the same lead twice is a skip
    owner = row.get("owner") if isinstance(row, dict) else None
    if owner in (None, ""):
        owner = None
    if not isinstance(owner, str) or not owner.strip():
        return {"line": NC_NO_OWNER, "allow": True}
    if owner.strip().casefold() == lead.strip().casefold():
        return None
    return {"line": "claim lead %s is not the KV row owner %s" % (lead, owner), "allow": False}


class OwnerType(unittest.TestCase):
    def test_a_non_string_owner_is_not_picked(self):
        wrong = (["Banner"], {}, 5, True, False, 10 ** 300, 1.5)
        self.assertEqual(len(wrong), 7)
        for owner in wrong:
            with self.subTest(owner=owner):
                out, moves, orders = go({"7": row(1, owner=owner)}, ["7"], {"7": ["cap"]}, "go")
                r = out["rows"][0]
                self.assertEqual((r["action"], moves, orders), ("skip", [], []))
                self.assertEqual(sum(NC_NAME in x for x in [r["skipped"]]), 1)
                self.assertIn("NOT CHECKED", r["skipped"])

    def test_none_missing_and_blank_owner_are_no_owner(self):
        for more in ({"owner": None}, {}, {"owner": "  "}):
            with self.subTest(more=more):
                out, moves, orders = go({"7": row(1, **more)}, ["7"], {"7": ["cap"]}, "go")
                r = out["rows"][0]
                self.assertEqual((r["action"], moves, orders), ("pick", [("7", 2)], ["refs/heads/row-7"]))
                self.assertEqual(r["not_checked"].count(NC_NO_OWNER), 1)

    def test_a_good_owner_rule_is_unchanged(self):
        rnd = random.Random(2055)
        names = ["cap", "CAP", " cap ", "banner", "cap0", "Banner"]
        for _ in range(200):
            r = {"owner": rnd.choice(names + [None, "", "  "])} if rnd.random() < 0.9 else {}
            owners = rnd.choice([["cap"], ["CAP"], ["cap", "cap"], ["cap", "stark"], None, [], "cap", ["banner"]])      # row 2162: a blank claim lead is now refused (test_defect_2162), so it left this old-rule list
            self.assertEqual(kv_pickup_plan.owner_gate(r, owners), old_gate(r, owners), (r, owners))

    def test_a_non_string_claim_lead_does_not_bypass_the_gate(self):
        out, moves, orders = go({"7": row(1, owner="Banner")}, ["7"], {"7": [5]}, "go")
        r = out["rows"][0]
        self.assertEqual((r["action"], moves, orders), ("skip", [], []))
        self.assertIn(NC_NAME, r["skipped"])


if __name__ == "__main__":
    unittest.main()
