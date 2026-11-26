"""25-11 10:28, ALAN ("Hawkeye also writes the 99-deep fix"; Lang's read of 4a2ae7b): an order whose event is as deep as the door takes is kept whole when it is refused, so it lands at the reopening as a less deep one does; what the door does not take is kept as before.
The reads of the store take it as well."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, envelope, ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import XE  # noqa: E402


def deep(n, leaf=1):
    for _ in range(n):
        leaf = [leaf]
    return leaf


def edit(n, **over):
    return {"kind": "BODY_EDITED", "hash": "v2", "x": deep(n), **over}


class Deep(unittest.TestCase):
    def test_every_depth_the_door_takes_lands(self):
        took = []
        for n in range(90, 105):
            t, u = L(5), L(5)
            door = u.do("FDE", edit(n))                                                                # on the open row
            t.do("Head", dict(CLOSE))
            self.assertIsNotNone(t.do("FDE", edit(n)))
            self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
            self.assertEqual(t.s["body_hash"], "v2" if door is None else "v1", n)
            self.assertTrue(t.rebuilt_equal())
            took.append(door is None)
        self.assertEqual((took[0], took[-1], sorted(took, reverse=True) == took), (True, False, True))

    def test_it_is_kept_whole(self):
        for n in (97, 98, 99):
            con = db.migrate(db.connect())
            env = {"ticket": "T", "event": {"kind": "X", "x": deep(n)}, "signed_by": "FDE", "order_ref": "o", "ts": 5}
            self.assertEqual(envelope.problems(env), [], n)
            envelope._reject(con, env, ["why"], 9)
            row = con.execute("SELECT ticket, signed_by, reason, ts, payload, json_valid(payload) FROM rejected").fetchone()
            self.assertEqual((json.loads(row[4]), row[5], tuple(row)[:4]), (env, 1, ("T", "FDE", "why", 5)), n)

    def test_beside_the_envelope_and_what_the_door_does_not_take(self):
        good = {"ticket": "T", "event": {"kind": "X", "x": deep(99)}, "signed_by": "FDE", "order_ref": "o", "ts": 5}
        for env, whole in ((dict(good, extra=deep(500)), True), (dict(good, extra={1: 2}), True), (dict(good, event={"kind": "X", "x": deep(101)}), False), (dict(good, event={"kind": "X", "x": deep(5000)}), False),
                           (dict(good, ts=2 ** 60), False), (dict(good, event={"kind": "X", "x": deep(99, 2 ** 60)}), False), (dict(good, order_ref=deep(99)), False)):
            con = db.migrate(db.connect())
            envelope._reject(con, env, ["why"], 9)
            kept = json.loads(con.execute("SELECT payload FROM rejected").fetchone()[0])
            self.assertEqual("unserialisable" not in kept, whole, list(env))
            if "extra" in env:
                self.assertEqual(kept, good)

    def test_the_order_again_after_the_landing_is_a_duplicate(self):
        t = L(5)
        t.do("Head", dict(CLOSE))
        env = {"ticket": "T", "event": edit(99), "signed_by": "FDE", "order_ref": "D1", "ts": t.ts + 60}
        self.assertEqual(ledger.submit(t.con, env, XE)["status"], "rejected")
        t.ts += 60
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["body_hash"], ledger.submit(t.con, dict(env, ts=t.ts + 60), XE)["status"]), ("v2", "duplicate"))


if __name__ == "__main__":
    unittest.main()
