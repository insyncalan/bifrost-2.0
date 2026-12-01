"""Row 1900: db.migrate refuses a notifier outbox file before its first write."""
import hashlib
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import db, notifier  # noqa: E402

LINE = "this file holds a notifier outbox and no ledger tables: nothing was written"
NOW = 1_800_000_000
FLAG = {"ticket": "T-1", "reason": "late", "lead": "Jarvis"}


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _tables(path):
    con = sqlite3.connect(path)
    try:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'")}
    finally:
        con.close()


def _migrate(path):
    con = db.connect(path)
    try:
        db.migrate(con)
    finally:
        con.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.d.name, "f.db")

    def tearDown(self):
        self.d.cleanup()

    def notifier_file(self):
        notifier.open_outbox(self.path).close()


class Refusal(Base):
    def test_a_new_notifier_file_is_refused_and_unchanged(self):
        self.notifier_file()
        before = _sha(self.path)
        with self.assertRaises(sqlite3.DatabaseError):
            _migrate(self.path)
        self.assertEqual(_sha(self.path), before)
        self.assertEqual(_tables(self.path), {"outbox"})

    def test_the_message_names_the_notifier_file(self):
        self.notifier_file()
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            _migrate(self.path)
        self.assertEqual(str(cm.exception), LINE)
        self.assertEqual(str(cm.exception).count("killed"), 0)

    def test_a_notifier_file_with_rows_keeps_them(self):
        con = notifier.open_outbox(self.path)
        self.assertEqual(notifier.notify(con, FLAG, NOW, lambda to, text, key: None, deadline="today")["status"], "sent")
        n = con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        con.close()
        self.assertGreater(n, 0)
        before = _sha(self.path)
        with self.assertRaises(sqlite3.DatabaseError):
            _migrate(self.path)
        con = sqlite3.connect(self.path)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], n)
        con.close()
        self.assertEqual(_sha(self.path), before)

    def test_a_second_call_refuses_and_the_notifier_still_works(self):
        self.notifier_file()
        for _ in range(2):
            with self.assertRaises(sqlite3.DatabaseError) as cm:
                _migrate(self.path)
            self.assertEqual(str(cm.exception), LINE)
        con = notifier.open_outbox(self.path)
        try:
            self.assertEqual(notifier.notify(con, FLAG, NOW, lambda to, text, key: None, deadline="today")["status"], "sent")
        finally:
            con.close()

    def test_an_empty_migrations_table_is_refused_too(self):
        self.notifier_file()
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")
        con.commit()
        con.close()
        before = _sha(self.path)
        with self.assertRaises(sqlite3.DatabaseError):
            _migrate(self.path)
        self.assertEqual(_sha(self.path), before)
        self.assertEqual(_tables(self.path), {"outbox", "schema_migrations"})


class Unchanged(Base):
    def test_a_file_that_lists_all_migrations_is_a_no_op(self):
        self.notifier_file()
        names = sorted(p.name for p in db.MIGRATIONS.glob("*.sql"))
        self.assertEqual(len(names), 8)
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")
        con.executemany("INSERT INTO schema_migrations (name) VALUES (?)", [(n,) for n in names])
        con.commit()
        con.close()
        before = _sha(self.path)
        _migrate(self.path)
        self.assertEqual(_sha(self.path), before)
        self.assertEqual(_tables(self.path), {"outbox", "schema_migrations"})

    def test_a_new_path_gets_all_migrations(self):
        _migrate(self.path)
        con = sqlite3.connect(self.path)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], 8)
        con.close()

    def test_a_ledger_file_migrates_twice_unchanged(self):
        _migrate(self.path)
        before = _sha(self.path)
        _migrate(self.path)
        self.assertEqual(_sha(self.path), before)


if __name__ == "__main__":
    unittest.main()
