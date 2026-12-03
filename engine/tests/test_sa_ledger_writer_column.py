"""Row 2041: event_log.writer stores the writer that proved itself (migration 0009)."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, ledger  # noqa: E402
from bifrost.roles import WRITER_ROLES  # noqa: E402

MIG = Path(HERE, "..", "migrations")


def env(ev, sid, ts, role="Dum-E", ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "x", "role": role, "ts": ts}


def old_file(tmp):
    """A database as the tower has it: migrated to 0008 only, with one event in it."""
    only08 = Path(tmp, "m")
    only08.mkdir()
    for f in sorted(MIG.glob("*.sql")):
        if f.name < "0009":
            (only08 / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    con = db.migrate(db.connect(str(Path(tmp, "l.db"))), only08)
    ledger.submit(con, env({"type": "TICKET_CREATED"}, "s1", 1))
    return con


class WriterColumn(unittest.TestCase):
    def test_the_real_writer_is_stored(self):
        con = db.migrate(db.connect())
        self.assertEqual(ledger.submit(con, env({"type": "TICKET_CREATED"}, "s1", 1, role="Jarvis"), writer="Jarvis")["status"], "accepted")
        self.assertEqual(con.execute("SELECT writer FROM event_log").fetchone()[0], "Jarvis")
        self.assertEqual(ledger.submit(con, env({"type": "TICKET_CREATED"}, "s2", 2, ticket="T2"))["status"], "accepted")      # the default stays Dum-E
        self.assertEqual(con.execute("SELECT writer FROM event_log WHERE ticket = 'T2'").fetchone()[0], "Dum-E")

    def test_every_writer_role_key_is_stored(self):
        con = db.migrate(db.connect())
        for i, w in enumerate(WRITER_ROLES, 1):
            role = WRITER_ROLES[w][0]
            self.assertEqual(ledger.submit(con, env({"type": "TICKET_CREATED"}, "w%d" % i, i, role=role, ticket="W%d" % i), writer=w)["status"], "accepted", w)
            self.assertEqual(con.execute("SELECT writer FROM event_log WHERE ticket = ?", ("W%d" % i,)).fetchone()[0], w)

    def test_an_unknown_writer_is_refused_by_the_check_not_only_by_the_code(self):
        con = db.migrate(db.connect())
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, actor, role, ts, time_dubai, content_sha, writer) "
                        "VALUES ('T1', 1, 'gh:x', 'gh', 'x', 'K', '{}', 'a', 'r', 1, 't', 'sha', 'Mallory')")

    def test_rows_of_0008_keep_their_data_and_triggers_after_0009(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = old_file(tmp)
            before = con.execute("SELECT * FROM event_log ORDER BY id").fetchall()
            self.assertEqual(len(before), 1)
            db.migrate(con)      # the whole folder: applies 0009
            self.assertEqual(con.execute("SELECT * FROM event_log ORDER BY id").fetchall(), before)
            self.assertEqual(ledger.submit(con, env({"type": "READY_CHECK_PASSED", "body_hash": "h"}, "s2", 2, role="Wanda"), writer="Wanda")["status"], "accepted")
            self.assertEqual([r[0] for r in con.execute("SELECT writer FROM event_log ORDER BY id")], ["Dum-E", "Wanda"])
            self.assertEqual([r[0] for r in con.execute("SELECT id FROM event_log ORDER BY id")], [1, 2])

    def test_triggers_still_refuse_update_delete_overwrite_and_a_gap(self):
        con = db.migrate(db.connect())
        ledger.submit(con, env({"type": "TICKET_CREATED"}, "s1", 1))
        names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='event_log'")}
        self.assertEqual(names, {"event_log_no_update", "event_log_no_delete", "event_log_no_overwrite", "event_log_next_seq"})
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("UPDATE event_log SET writer = 'Alan'")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("DELETE FROM event_log")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("INSERT OR REPLACE INTO event_log (id, ticket, seq, event_id, source, source_id, kind, body, actor, role, ts, time_dubai, content_sha, writer) "
                        "VALUES (1, 'T1', 1, 'gh:s1', 'gh', 's1', 'K', '{}', 'a', 'r', 1, 't', 'sha', 'Dum-E')")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, actor, role, ts, time_dubai, content_sha, writer) "
                        "VALUES ('T1', 5, 'gh:s5', 'gh', 's5', 'K', '{}', 'a', 'r', 1, 't', 'sha', 'Dum-E')")

    def test_migration_is_recorded_once_and_a_second_migrate_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            con = old_file(tmp)
            db.migrate(con)
            sql1 = con.execute("SELECT group_concat(sql) FROM sqlite_master WHERE tbl_name='event_log'").fetchone()[0]
            db.migrate(con)
            self.assertEqual(con.execute("SELECT count(*) FROM schema_migrations WHERE name = '0009_event_log_writer.sql'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT group_concat(sql) FROM sqlite_master WHERE tbl_name='event_log'").fetchone()[0], sql1)
            self.assertEqual(con.execute("SELECT count(*) FROM event_log").fetchone()[0], 1)
            self.assertIsNone(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'event_log_new'").fetchone())


if __name__ == "__main__":
    unittest.main()
