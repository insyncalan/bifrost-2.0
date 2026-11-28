"""P11-13: pins the connect flags of ledger_check._open_ro (immutable=1 and mode=ro).
The -wal refusal in _open_ro runs before the connect, so the older tests need neither flag; these two do.
Pin of existing code: expected GREEN on main (nothing is missing). sqlite3 library version when written: 3.45.1.
"""
import os
import shutil
import sqlite3
import tempfile
import unittest

from bifrost import ledger_check


def _make_wal_ledger(path):
    """A small ledger file left in WAL journal mode with no -wal/-shm beside it (writer closed)."""
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE event_log (ticket TEXT, seq INTEGER)")
    con.execute("CREATE TABLE ticket_state (ticket TEXT, state TEXT)")
    con.execute("INSERT INTO event_log VALUES ('T-1', 1)")
    con.commit()
    con.close()


class OpenModes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="p11_open_modes_")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, "ledger.db")
        _make_wal_ledger(self.path)
        self.assertEqual(sorted(os.listdir(self.dir)), ["ledger.db"], "precondition: no side files")

    def test_open_and_close_leave_the_directory_unchanged(self):
        before = sorted(os.listdir(self.dir))
        con, why = ledger_check._open_ro(self.path)
        self.assertIsNone(why)
        con.execute("SELECT COUNT(*) FROM event_log").fetchone()
        during = sorted(os.listdir(self.dir))
        con.close()
        after = sorted(os.listdir(self.dir))
        self.assertEqual(during, before, "opening/reading made a file (immutable=1 missing?)")
        self.assertEqual(after, before, "closing left a file (immutable=1 missing?)")

    def test_write_through_the_connection_is_refused(self):
        con, why = ledger_check._open_ro(self.path)
        self.assertIsNone(why)
        self.addCleanup(con.close)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("INSERT INTO event_log VALUES ('T-1', 2)")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
