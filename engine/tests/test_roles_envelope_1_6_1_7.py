"""Items 1.6 and 1.7: roles not names; an incomplete envelope is refused and kept in `rejected`."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, envelope, roles  # noqa: E402

NAMES = ["Wanda", "Hawkeye", "Jarvis", "Alan", "Romanoff", "Lang", "Cap", "Banner", "Stark", "Friday", "Dum-E", "head", "fde", "HEAD", " Head", "Head ", "Human2", "", None, 5]


def good(**kw):
    e = dict(ticket="T1", event={"kind": "CREATED"}, signed_by="Head", order_ref="ORD-1", ts=100, to_state="S0")
    e.update(kw)
    return e


class Roles(unittest.TestCase):
    def test_the_seven_roles(self):
        self.assertEqual(roles.ROLES, ("FDE", "Product Manager", "Head", "Human", "CI", "Scheduler", "wanda"))
        for r in roles.ROLES:
            self.assertTrue(roles.is_role(r))

    def test_names_and_variants_are_never_roles(self):
        for n in NAMES:
            self.assertFalse(roles.is_role(n), n)

    def test_check_signer(self):
        self.assertEqual(roles.check_signer(["Head"], "Head"), "")
        self.assertIn("may not sign", roles.check_signer(["Head"], "FDE"))
        self.assertIn("not a role", roles.check_signer(["Head"], "Jarvis"))


class Envelope(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def count(self, table):
        return self.con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_a_complete_envelope_is_accepted(self):
        self.assertEqual(envelope.problems(good()), [])
        kind, seq = envelope.submit(self.con, good())
        self.assertEqual(kind, "accepted")
        self.assertEqual((self.count("events"), self.count("rejected")), (1, 0))

    def test_each_missing_field_is_refused_and_kept(self):
        for field in ("ticket", "event", "signed_by", "order_ref", "ts"):
            e = good()
            del e[field]
            kind, rid = envelope.submit(self.con, e, now=7)
            self.assertEqual(kind, "rejected", field)
            r = self.con.execute("SELECT reason, payload FROM rejected WHERE id=?", (rid,)).fetchone()
            self.assertIn(field.replace("event", "event"), r["reason"], field)
            self.assertNotIn("event", json.loads(r["payload"]) if field == "event" else {})
        self.assertEqual((self.count("events"), self.count("rejected")), (0, 5))

    def test_blank_and_wrong_typed_values_are_refused(self):
        for kw in (dict(order_ref=""), dict(order_ref="  "), dict(ticket=""), dict(ts=0), dict(ts=-5), dict(ts=1.5), dict(ts="9"), dict(ts=True),
                   dict(event={}), dict(event={"kind": ""}), dict(event="x"), dict(signed_by=None)):
            self.assertEqual(envelope.submit(self.con, good(**kw))[0], "rejected", kw)
        self.assertEqual(self.count("events"), 0)

    def test_a_name_as_signer_is_refused_and_the_row_is_not_written(self):
        for n in NAMES[:-3]:
            if n:
                self.assertEqual(envelope.submit(self.con, good(signed_by=n))[0], "rejected", n)
        self.assertEqual(self.count("events"), 0)
        self.assertEqual(self.count("tickets"), 0)

    def test_not_an_object_is_refused(self):
        for bad in (None, [], "x", 3):
            self.assertEqual(envelope.submit(self.con, bad)[0], "rejected")
        self.assertEqual(self.count("rejected"), 4)

    def test_rejected_row_keeps_what_was_sent(self):
        envelope.submit(self.con, good(signed_by="Jarvis", ticket="T77"), now=9)
        r = self.con.execute("SELECT * FROM rejected").fetchone()
        self.assertEqual((r["ticket"], r["signed_by"]), ("T77", "Jarvis"))
        self.assertEqual(json.loads(r["payload"])["signed_by"], "Jarvis")

    def test_no_clock_is_read(self):
        import time
        real = time.time
        time.time = lambda: (_ for _ in ()).throw(AssertionError("the clock was read"))
        try:
            envelope.submit(self.con, good())
            envelope.submit(self.con, good(order_ref=""))
        finally:
            time.time = real

    def test_the_database_refuses_even_if_the_code_is_bypassed(self):   # defence in depth: the triggers of migration 0002
        import sqlite3
        with self.assertRaises(sqlite3.DatabaseError):
            db.append_event(self.con, "T1", {"kind": "X"}, "Wanda", "o", 1)
        with self.assertRaises(sqlite3.DatabaseError):
            db.append_event(self.con, "T1", {"kind": "X"}, "Head", "", 1)
        self.assertEqual(self.count("events"), 0)
        self.assertEqual(self.count("tickets"), 0)           # the failed write rolled the ticket row back too


if __name__ == "__main__":
    unittest.main()
