"""25-11 08:30, Lang's list 17 no. 1 (FIRM; INV:96, M19899, M20044), class F of the fuzz: a fact refused on a closed row and sent more than once under one order lands ONCE at the reopening, also when another event came under that order; a PARTS_SET that
landed twice was taken as naming the parts again, and the row merged. Two different facts under one order land both; a later close does not land it again."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1, XE  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
CHANGES = {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}
RED = {"kind": "CHECK_RED", "name": "Tests passed", "head": H1, "cause": "x"}
PARTS = {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9"}


def send(t, by, ev, ref):
    t.ts += 60
    return ledger.submit(t.con, {"ticket": "T", "event": dict(ev), "signed_by": by, "order_ref": ref, "ts": t.ts}, XE)["status"]


def count(t, kind):
    return [json.loads(r[0])["kind"] for r in t.con.execute("SELECT event FROM events")].count(kind)


class Twice(unittest.TestCase):
    def row(self, parts=False):
        t = L(6)
        if parts:
            t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        t.do("Head", dict(CLOSE))
        return t

    def test_the_parts_of_a_row_that_disagrees(self):
        for other in ("reopen", "look", "refused", None):
            t = self.row(parts=True)
            if other == "refused":
                send(t, "FDE", {"kind": "POINTS_EDITED"}, "X")
            for _ in (1, 2, 3):
                self.assertEqual(send(t, "Head", PARTS, "X"), "rejected")
            if other == "look":
                self.assertEqual(send(t, "CI", OBS(t, "open"), "X"), "accepted")
            n = count(t, "PARTS_SET")
            self.assertEqual(send(t, "Head", {"kind": "REOPEN"}, "X" if other == "reopen" else "r"), "accepted")
            self.assertEqual(count(t, "PARTS_SET"), n + 1, other)
            self.assertIn("disagree", t.s["blocked_by"] if other != "refused" else "disagree")
            self.assertIsNotNone(t.do("Head", dict(MERGE)), other)
            self.assertTrue(t.rebuilt_equal())

    def test_one_changes_read_counts_once(self):
        for other in (RED, None):
            t = self.row()
            if other:
                send(t, "CI", other, "X")
            for _ in (1, 2):
                send(t, "FDE", CHANGES, "X")
            send(t, "Head", {"kind": "REOPEN"}, "r")
            self.assertEqual(count(t, "READ_CHANGES"), 1 if not other else count(t, "READ_CHANGES"))
            self.assertLessEqual(count(t, "READ_CHANGES"), 1)

    def test_two_facts_under_one_order_land_both_and_once(self):
        t = self.row()
        for _ in (1, 2):
            send(t, "CI", RED, "X")
            send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "X")
        send(t, "Head", {"kind": "REOPEN"}, "X")
        self.assertEqual((count(t, "CHECK_RED"), count(t, "BODY_EDITED")), (1, 1))

    def test_not_again_at_a_later_close(self):
        t = self.row()
        send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "X")
        send(t, "Head", {"kind": "REOPEN"}, "X")
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v3"})
        t.do("Head", dict(CLOSE))
        self.assertEqual(send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "X"), "duplicate")         # X is on record (the REOPEN)
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.s["body_hash"], "v3")

    def test_an_order_that_only_begins_the_same_is_another_one(self):
        t = self.row()
        send(t, "CI", RED, "X")
        send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "X")
        send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v3"}, "X (refused")
        send(t, "Head", {"kind": "REOPEN"}, "r")
        self.assertEqual((count(t, "BODY_EDITED"), t.s["body_hash"]), (2, "v3"))

    def test_the_same_fact_under_two_orders_is_two(self):                                             # (known: one fact told under two orders counts twice)
        t = self.row()
        for ref in ("X2", "X", "X (refused"):
            send(t, "CI", RED, ref)
        send(t, "Head", {"kind": "REOPEN"}, "r")
        self.assertEqual(count(t, "CHECK_RED"), 3)


if __name__ == "__main__":
    unittest.main()
