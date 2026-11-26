"""Box 4.3, finding 15 of the independent red team (26-11): a second writer got 'database is locked' and its event was recorded nowhere. The write door (ledger.submit) asks a busy
database again: ledger.BUSY_TRIES tries in all for the write lock and for the COMMIT, a pause (ledger._wait) between them; after the last try the database's own error is raised as it
was, nothing is written, and the same order sent again goes in. No sleep here: the pause is the test's seam, and what holds the file lets go inside it."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from xhelpers import XE, XT  # noqa: E402


class BusyDatabase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        f = os.path.join(self.dir, "l.db")
        db.migrate(db.connect(f)).close()
        self.a, self.b = db.connect(f), db.connect(f)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.b.execute("PRAGMA busy_timeout = 0")                               # the try itself does not wait: only the door's own tries are counted
        for n, (by, ev, ts) in enumerate(XT(2).log):
            self.assertEqual(self.sent(self.a, ev, by, f"p{n}", ts)["status"], "accepted")
        self.ts, self.waits = ts + 60, []

    def sent(self, con, ev, by, ref, ts):
        return ledger.submit(con, {"ticket": "T", "event": dict(ev), "signed_by": by, "order_ref": ref, "ts": ts}, XE)

    def n(self, table="events"):
        return self.a.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def pause(self, let_go_at=None, let_go=None):
        def wait(n):
            self.waits.append(n)
            if n == let_go_at:
                let_go()
        return mock.patch.object(ledger, "_wait", wait)

    def test_a_writer_that_finds_the_file_held_comes_again_and_its_event_is_recorded(self):
        before = self.n()
        self.a.execute("BEGIN IMMEDIATE")                                       # another writer holds the write lock
        with self.pause(2, lambda: self.a.execute("COMMIT")):
            got = self.sent(self.b, {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts)
        self.assertEqual((got["status"], self.waits), ("accepted", [1, 2]))     # the third try got in
        self.assertEqual((self.n(), self.n("rejected"), self.b.in_transaction), (before + 1, 0, False))

    def test_the_tries_are_bounded_and_then_the_error_is_said_and_nothing_is_lost_silently(self):
        before = self.n()
        self.assertEqual(ledger.BUSY_TRIES, 5)
        self.a.execute("BEGIN IMMEDIATE")
        with self.pause(), self.assertRaises(sqlite3.OperationalError) as e:
            self.sent(self.b, {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts)
        self.assertEqual((str(e.exception), self.waits), ("database is locked", [1, 2, 3, 4]))      # 5 tries, a pause after each but the last
        self.assertFalse(self.b.in_transaction)
        self.a.execute("COMMIT")
        self.assertEqual((self.n(), self.n("rejected")), (before, 0))
        self.assertEqual(self.sent(self.b, {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts)["status"], "accepted")      # the same order again: it was not on record

    def test_a_commit_that_finds_a_reader_on_the_file_is_asked_again(self):
        before = self.n()
        self.a.execute("BEGIN")
        self.a.execute("SELECT count(*) FROM events").fetchall()                # a reader in its transaction: the writer can write, its COMMIT must wait for it
        with self.pause(1, lambda: self.a.execute("COMMIT")):
            got = self.sent(self.b, {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts)
        self.assertEqual((got["status"], self.waits), ("accepted", [1]))
        self.assertEqual((self.n(), self.b.in_transaction), (before + 1, False))

    def test_an_error_that_is_not_a_busy_file_is_not_asked_again(self):
        class Broken:
            def __init__(self, con):
                self.con = con

            def __getattr__(self, name):
                return getattr(self.con, name)

            def execute(self, sql, *a):
                if sql.startswith("BEGIN"):
                    raise sqlite3.OperationalError("disk I/O error")
                return self.con.execute(sql, *a)
        with self.pause(), self.assertRaises(sqlite3.OperationalError) as e:
            self.sent(Broken(self.b), {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts)
        self.assertEqual((str(e.exception), self.waits), ("disk I/O error", []))

    def test_a_bad_envelope_is_listed_although_the_file_was_held(self):
        rejected = self.n("rejected")
        self.a.execute("BEGIN IMMEDIATE")
        with self.pause(1, lambda: self.a.execute("COMMIT")):
            got = ledger.submit(self.b, {"ticket": "T", "event": {"kind": "HEADER_EDITED"}, "signed_by": "FDE", "ts": self.ts}, XE)      # no order
        self.assertEqual((got["status"], self.waits, self.n("rejected")), ("rejected", [1], rejected + 1))


if __name__ == "__main__":
    unittest.main()
