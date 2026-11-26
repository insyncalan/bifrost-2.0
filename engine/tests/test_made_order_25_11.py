"""25-11 13:03, Jarvis (M21058) on the reader of the landing (_landed, ledger.py): a typed order that only reads like the one a landing makes hid a fact. The made-up order is exact: 'X (refused, 5)' or 'X (refused, 5, 2)' (a second number
from 2), ASCII, no leading zero; its number counts only when that refused row is of this very order AND holds the same event. READING (the safe side, the same hole by another door): it counts only when X itself was on record
before it: a landing makes an order only when X is taken, so a typed one whose number was guessed ahead, or names a refusal of the open row, is not one. X on record cannot be refused again, so nothing is landed twice by it."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import envelope, ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from test_twice_25_11 import RED, count, send  # noqa: E402
from xhelpers import H1, POINTS  # noqa: E402

EDIT, EDIT3, REOPEN = {"kind": "BODY_EDITED", "hash": "v2"}, {"kind": "BODY_EDITED", "hash": "v3"}, {"kind": "REOPEN"}
REVERT = {"kind": "PR_REVERTED"}
CHANGES = {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}


def last(t):
    return t.con.execute("SELECT max(id) FROM rejected").fetchone()[0] or 0


class Hidden(unittest.TestCase):
    def lands(self, t, why):
        """X was refused with EDIT while closed, the row is opened: the edit is in force, the row does not merge."""
        self.assertEqual(send(t, "Head", REOPEN, "r"), "accepted", why)
        self.assertEqual(t.s["body_hash"], "v2", why)
        self.assertIn("X", [r[0] for r in t.con.execute("SELECT order_ref FROM events")], why)
        self.assertIsNotNone(t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), why)
        self.assertTrue(t.rebuilt_equal(), why)

    def test_the_readers_input_a_refusal_of_another_event(self):
        t = L(6)
        self.assertEqual(send(t, "CI", REVERT, "X"), "rejected")                                    # on the open row: nothing is merged
        self.assertEqual(send(t, "FDE", EDIT, f"X (refused, {last(t)})"), "accepted")
        send(t, "FDE", EDIT3, "Y")
        t.do("Head", dict(CLOSE))
        self.assertEqual(send(t, "FDE", EDIT, "X"), "rejected")
        self.lands(t, "another event")

    def test_a_number_guessed_ahead(self):
        t = L(6)
        self.assertEqual(send(t, "FDE", EDIT, f"X (refused, {last(t) + 1})"), "accepted")
        send(t, "FDE", EDIT3, "Y")
        t.do("Head", dict(CLOSE))
        self.assertEqual(send(t, "FDE", EDIT, "X"), "rejected")
        self.lands(t, "guessed")

    def test_a_refusal_of_the_open_row_with_the_same_event(self):
        t = L(3)
        self.assertEqual(send(t, "FDE", CHANGES, "X"), "rejected")                                  # not in reads yet
        ref = f"X (refused, {last(t)})"
        for n in ("Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards"):
            t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1})
        self.assertEqual(send(t, "FDE", CHANGES, ref), "accepted")
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        self.assertEqual(t.s["stage"], 5)
        t.do("Head", dict(CLOSE))
        self.assertEqual(send(t, "FDE", CHANGES, "X"), "rejected")
        send(t, "Head", REOPEN, "r")
        self.assertEqual((t.s["stage"], count(t, "READ_CHANGES")), (4, 2))


class Exact(unittest.TestCase):
    """_landed itself: X is on record with another event, the refusals are there, and then the order that reads like a made one, with the edit."""

    def landed(self, like, held=EDIT, order="X", first="X", ticket="T"):
        t = L(6)
        rid = envelope._reject(t.con, {"ticket": ticket, "event": dict(held), "signed_by": "FDE", "order_ref": order, "ts": 1}, ["the ticket is closed (withdrawn): only REOPEN is accepted [after event 1]"], 1)
        while rid < 12:
            rid = envelope._reject(t.con, {"ticket": ticket, "event": dict(held), "signed_by": "FDE", "order_ref": order, "ts": 1}, ["the ticket is closed (withdrawn): only REOPEN is accepted [after event 1]"], 1)
        for ref, ev in ((first, {"kind": "ACTIVITY", "what": "n"}), (like, EDIT)):
            self.assertEqual(send(t, "FDE", ev, ref), "accepted")
        return ledger._landed(t.con, "T", "X", EDIT)

    def test_what_the_ledger_writes(self):
        for like in ("X (refused, 2)", "X (refused, 9)", "X (refused, 10)", "X (refused, 2, 2)", "X (refused, 12, 9)", "X (refused, 2, 10)", "X (refused, 2, 123456789012345)"):
            self.assertTrue(self.landed(like), like)

    def test_what_it_never_writes(self):
        for like in ("X (refused, 02)", "X (refused, ２)", "X (refused, ٢)", "X (refused, 1２)", "X (refused, 1٢)", "X (refused, 2, 1)", "X (refused, 2, 0)", "X (refused, 2, 02)", "X (refused, 2, ２)", "X (refused, 2, 1２)", "X (refused, 2)\n",
                     "X (refused, 2, 2)\n", "X (refused, 0)", "X (refused, 13)", "X (refused,2)", "X (refused, 2,2)", "X (refused, )", "X (refused, 2, )", "X (refused, 2, 2, 2)", "X(refused, 2)", "X (refused, +2)", "X (refused, 2, 1234567890123456)",
                     f"X (refused, {'1' * 5000})", "X (refused, 2", "X (late, 2)", "x (refused, 2)"):
            self.assertFalse(self.landed(like), like)

    def test_the_refused_row_is_of_this_order_and_holds_this_event(self):
        self.assertFalse(self.landed("X (refused, 2)", held=EDIT3))
        self.assertFalse(self.landed("X (refused, 2)", held=dict(EDIT, kind="HEADER_EDITED")))
        self.assertFalse(self.landed("X (refused, 2)", order="Y"))
        self.assertFalse(self.landed("X (refused, 2)", ticket="U"))
        self.assertTrue(self.landed("X (refused, 2)", held=dict(EDIT, lands="x")))                  # the keys only the ledger writes are not of the event

    def test_only_when_x_was_on_record_before(self):
        self.assertFalse(self.landed("X (refused, 2)", first="W"))
        t = L(6)
        for ref in ("X (refused, 2)", "X"):
            for _ in range(3):
                envelope._reject(t.con, {"ticket": "T", "event": dict(EDIT), "signed_by": "FDE", "order_ref": "X", "ts": 1}, ["the ticket is closed (withdrawn)"], 1)
            send(t, "FDE", EDIT if ref != "X" else {"kind": "ACTIVITY", "what": "n"}, ref)
        self.assertFalse(ledger._landed(t.con, "T", "X", EDIT))

    def test_a_refusal_that_cannot_be_read_is_none(self):
        t = L(6)
        for payload in ("1" * 5000, "[1]", "3", "null", '{"order_ref": "X"}', '{"order_ref": "X", "event": 3}', '{"order_ref": "X", "event": null}', '{"order_ref": "X", "event": [1]}'):
            t.con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (1, 'T', 'FDE', 'the ticket is closed (x)', ?)", (payload,))
        send(t, "FDE", {"kind": "ACTIVITY", "what": "n"}, "X")
        send(t, "FDE", EDIT, "X (refused, 5)")
        self.assertFalse(ledger._landed(t.con, "T", "X", EDIT))


class Still(unittest.TestCase):
    def test_a_fact_told_twice_still_lands_once(self):
        for opener in ("r", "X"):
            t = L(6)
            t.do("Head", dict(CLOSE))
            for _ in range(2):
                send(t, "CI", RED, "X")
                send(t, "FDE", EDIT, "X")
            self.assertEqual(send(t, "Head", REOPEN, opener), "accepted")
            self.assertEqual((count(t, "CHECK_RED"), count(t, "BODY_EDITED")), (1, 1), opener)
            self.assertTrue(t.rebuilt_equal())
            self.assertEqual(json.loads(t.con.execute("SELECT event FROM events ORDER BY seq DESC").fetchone()[0])["kind"], "BODY_EDITED")


if __name__ == "__main__":
    unittest.main()
