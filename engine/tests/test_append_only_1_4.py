"""Item 1.4: the `events` table refuses UPDATE and DELETE, and every way round them that SQLite offers.
Evidence: each hostile statement fails, and the table is byte-for-byte what it was (a checksum of every row before and after)."""
import hashlib
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db  # noqa: E402
import fixtures  # noqa: E402


def checksum(con):
    h = hashlib.sha256()
    for r in con.execute("SELECT * FROM events ORDER BY seq"):
        h.update(repr(tuple(r)).encode())
    return h.hexdigest(), con.execute("SELECT COUNT(*) FROM events").fetchone()[0]


class AppendOnly(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for e in fixtures.make_events(seed=3, tickets=3, per_ticket=10):
            db.append_event(self.con, **e)
        self.before = checksum(self.con)

    def refused(self, sql, params=()):
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            self.con.execute(sql, params)
        self.assertEqual(checksum(self.con), self.before, f"the events table changed although the statement failed: {sql}")
        return str(cm.exception)

    def test_a_new_event_can_still_be_added(self):                      # positive control: the guard is not "refuse everything"
        n = self.before[1]
        db.append_event(self.con, ticket="T9999", event={"kind": "CREATED"}, signed_by="Head", order_ref="ORD-x", ts=1, to_state="S0")
        self.assertEqual(checksum(self.con)[1], n + 1)

    def test_update_is_refused(self):
        self.assertIn("UPDATE refused", self.refused("UPDATE events SET signed_by = 'Human' WHERE seq = 1"))
        self.assertIn("UPDATE refused", self.refused("UPDATE events SET ts = ts + 1"))

    def test_delete_is_refused(self):
        self.assertIn("DELETE refused", self.refused("DELETE FROM events WHERE seq = 1"))
        self.assertIn("DELETE refused", self.refused("DELETE FROM events"))

    def test_insert_or_replace_over_an_existing_seq_is_refused(self):   # REPLACE deletes the old row without firing the delete trigger
        for verb in ("INSERT OR REPLACE", "REPLACE"):
            self.assertIn("cannot be written again", self.refused(
                f"{verb} INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES (1, 'T1000', '{{}}', 'Human', 'x', 1)"))

    def test_upsert_over_an_existing_seq_is_refused(self):
        self.refused("INSERT INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES (1, 'T1000', '{}', 'Human', 'x', 1) "
                     "ON CONFLICT(seq) DO UPDATE SET signed_by = 'Human'")

    def test_replace_is_refused_even_with_recursive_triggers_off_and_on(self):
        for flag in ("OFF", "ON"):
            self.con.execute(f"PRAGMA recursive_triggers = {flag}")
            self.refused("INSERT OR REPLACE INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES (2, 'T1000', '{}', 'Human', 'x', 1)")

    def test_a_reused_seq_by_a_plain_insert_is_refused(self):
        self.refused("INSERT INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES (1, 'T1000', '{}', 'Human', 'x', 1)")

    def test_known_limit_dropping_the_table_is_not_a_trigger_matter(self):
        # SQLite has no right system: a writer that may DROP TABLE can still do it. The design closes that with the role
        # grant (ledger_writer has no such right) on the server database; here the limit is recorded, not hidden.
        self.con.execute("DROP TABLE events")
        with self.assertRaises(sqlite3.OperationalError):
            self.con.execute("SELECT 1 FROM events")


if __name__ == "__main__":
    unittest.main()
