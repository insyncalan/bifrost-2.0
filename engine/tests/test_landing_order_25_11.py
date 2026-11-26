"""25-11 10:45, ALAN (the other product faults of Lang's read of 4a2ae7b): 7 (LOW-MED), 8 and 19 (LOW), one repair of the landing at a reopening; list 17 no. 1, 'never an order already on record', its other half. The made-up order of a fact that lands is free,
whatever orders are on record; a typed order that reads like one hides no fact; a fact told twice lands once whatever typed keys of the ledger's own it carries, and it lands without them."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L  # noqa: E402
from test_twice_25_11 import MERGE, PARTS, RED, count, send  # noqa: E402

EDIT, REOPEN = {"kind": "BODY_EDITED", "hash": "v2"}, {"kind": "REOPEN"}


def refs(t):
    return [r[0] for r in t.con.execute("SELECT order_ref FROM events ORDER BY seq")]


class Free(unittest.TestCase):
    def two(self, typed):
        """RED and EDIT under X, refused; `typed`: the orders that read like the made-up ones, on record."""
        t = L(6)
        for n, ref in enumerate(typed):
            self.assertEqual(send(t, "FDE", {"kind": "ACTIVITY", "what": f"n{n}"}, ref), "accepted")
        t.do("Head", dict(CLOSE))
        for _ in range(2):                                                                             # each is told twice
            send(t, "CI", RED, "X")
            send(t, "FDE", EDIT, "X")
        return t

    def test_the_made_up_order_is_on_record(self):
        for typed in (("X (refused, 1)",), ("X (refused, 2)",), ("X (refused, 1)", "X (refused, 2)"), ("X (refused, 2)", "X (refused, 2, 2)"), tuple(f"X (refused, {n})" for n in range(1, 9))):
            for opener in ("r", "X"):
                t = self.two(typed)
                self.assertEqual(send(t, "Head", REOPEN, opener), "accepted", (typed, opener))
                self.assertEqual((count(t, "CHECK_RED"), count(t, "BODY_EDITED"), t.s["body_hash"]), (1, 1, "v2"), (typed, opener))
                self.assertEqual(len(set(refs(t))), len(refs(t)))
                self.assertTrue(t.rebuilt_equal())
                t.do("Head", dict(CLOSE))                                                              # and not again at a later opening
                t.do("Head", dict(REOPEN))
                self.assertEqual((count(t, "CHECK_RED"), count(t, "BODY_EDITED")), (1, 1), (typed, opener))

    def test_the_like_order_itself_was_refused_while_closed(self):
        for first in (True, False):
            t = L(6)
            t.do("Head", dict(CLOSE))
            orders = [("FDE", {"kind": "BODY_EDITED", "hash": "v3"}, "X (refused, 2)"), ("CI", RED, "X")]
            for by, ev, ref in orders if first else orders[::-1]:
                send(t, by, ev, ref)
            self.assertEqual(send(t, "Head", REOPEN, "X"), "accepted", first)
            self.assertEqual((count(t, "CHECK_RED"), count(t, "BODY_EDITED")), (1, 1), first)

    def test_the_order_of_a_late_event(self):
        for k in range(1, 4):
            t = L(8)
            t.do("Head", dict(CLOSE))
            self.assertEqual(send(t, "CI", {"kind": "PR_REVERTED"}, "Z"), "accepted")
            seq = t.con.execute("SELECT max(seq) FROM events").fetchone()[0]
            u = L(8)
            for ref in [f"Z (late, {seq + k})", f"Z (late, {seq + k}, 2)"][:k]:
                self.assertEqual(send(u, "FDE", {"kind": "ACTIVITY", "what": "n"}, ref), "accepted")
            u.do("Head", dict(CLOSE))
            send(u, "CI", {"kind": "PR_REVERTED"}, "Z")
            self.assertEqual(send(u, "Head", REOPEN, "r"), "accepted", k)
            self.assertIsNone(u.s["merged"])
            self.assertEqual((u.s["late_alarm"], u.rebuilt_equal()), (None, True))
        t = L(8)                                                                                       # every number near it
        for n in range(1, 60):
            send(t, "FDE", {"kind": "ACTIVITY", "what": "n"}, f"Z (late, {n})")
            for like in ("Z (late, {0}) (refused, {0})", "Z (refused, {0})", "Z (refused, {0}, 2)"):
                send(t, "FDE", {"kind": "ACTIVITY", "what": "n"}, like.format(n))
        t.do("Head", dict(CLOSE))
        send(t, "CI", {"kind": "PR_REVERTED"}, "Z")
        self.assertEqual(send(t, "Head", REOPEN, "r"), "accepted")
        self.assertIsNone(t.s["merged"])


class Hides(unittest.TestCase):
    def test_a_typed_order_that_begins_like_one_hides_no_fact(self):
        for ref in ("X (refused, ", "X (refused, a)", "X (refused, 1) b", "X (refused, 1", "X (refused, 99)", "X (refused, 99, 2)"):
            t = L(6)
            self.assertEqual(send(t, "FDE", EDIT, ref), "accepted")
            send(t, "FDE", {"kind": "BODY_EDITED", "hash": "h3"}, "Y")
            t.do("Head", dict(CLOSE))
            self.assertEqual(send(t, "FDE", EDIT, "X"), "rejected")
            send(t, "Head", REOPEN, "r")
            self.assertEqual((t.s["body_hash"], count(t, "BODY_EDITED")), ("v2", 3), ref)


class Typed(unittest.TestCase):
    def row(self):
        t = L(6)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        t.do("Head", dict(CLOSE))
        return t

    def test_the_ledger_s_own_keys_typed(self):
        for keys in ({"lands": "ledger"}, {"lands": "x"}, {"refused_amendments": ["h"]}, {"lands": 1, "refused_amendments": 2}):
            for a, b in ((keys, keys), ({}, keys), (keys, {})):
                for opener in ("r", "X"):
                    t = self.row()
                    n = count(t, "PARTS_SET")
                    for extra in (a, b):
                        self.assertEqual(send(t, "Head", {**PARTS, **extra}, "X"), "rejected")
                    self.assertEqual(send(t, "Head", REOPEN, opener), "accepted")
                    self.assertEqual(count(t, "PARTS_SET"), n + 1, (a, b, opener))
                    self.assertIsNotNone(t.do("Head", dict(MERGE)))
                    landed = [json.loads(r[0]) for r in t.con.execute("SELECT event FROM events") if '"PARTS_SET"' in r[0]][-1]
                    self.assertEqual(landed, PARTS)


if __name__ == "__main__":
    unittest.main()
