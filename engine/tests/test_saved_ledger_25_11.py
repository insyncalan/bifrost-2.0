"""Lang's list 1 (25-11), reproduced: a SAVED ledger file could not be opened a second time (every migration ran again: 'table events already exists'), and pin, unpin, pin left the row unpinned
('already applied'). LIMIT: a file saved before the migrations were recorded is recognised by what is in it."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger  # noqa: E402
from xhelpers import XE, XT  # noqa: E402


def fill(con):
    for n, (by, ev, ts) in enumerate(XT(3).log):
        assert ledger.submit(con, {"ticket": "1500", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"


class Saved(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.f = os.path.join(self.dir, "l.db")

    def dump(self, f):
        con = sqlite3.connect(f)
        out = list(con.iterdump())
        con.close()
        return out

    def test_a_saved_file_opens_again_and_nothing_in_it_changes(self):
        con = db.migrate(db.connect(self.f))
        fill(con)
        con.close()
        before = self.dump(self.f)
        for _ in range(2):
            con = db.migrate(db.connect(self.f))
            con.close()
        self.assertEqual(self.dump(self.f), before)

    def test_the_cli_works_on_a_saved_file_call_after_call(self):
        con = db.migrate(db.connect(self.f))
        fill(con)
        con.close()
        out = []
        for a in (["correct", "1500", "3", "--reason", "keep", "--by", "w", "--pin", "--expires", "4000000000", "--apply"], ["unpin", "1500", "--reason", "r", "--by", "w", "--apply"]):
            self.assertEqual(cli.main(a + ["--db", self.f], engine=XE, out=out.append, now=1_700_100_000), 0, out)

    def test_a_file_saved_by_the_earlier_code_gets_only_what_it_lacks(self):
        for upto in (1, 2, 3, 4, 5):
            f = os.path.join(self.dir, f"old{upto}.db")
            con = db.connect(f)
            for m in sorted(db.MIGRATIONS.glob("*.sql"))[:upto]:
                con.executescript(m.read_text())                                  # the earlier code kept no list
            con.close()
            con = db.migrate(db.connect(f))
            fill(con)
            cols = {r[1] for r in con.execute("PRAGMA table_info(tickets)")}
            self.assertIn("work_state", cols, upto)
            db.append_event(con, "T9", {"kind": "X"}, "wanda", "o-w", 1)             # the newest signer trigger is there
            with self.assertRaises(sqlite3.IntegrityError):
                db.append_event(con, "T9", {"kind": "X"}, "Wanda", "o-n", 1)
            con.close()

    def test_a_migration_that_fails_is_not_recorded_as_done(self):
        folder = Path(self.dir) / "m"
        shutil.copytree(db.MIGRATIONS, folder)
        (folder / "0099_bad.sql").write_text("CREATE TABLE good_one (x);\nTHIS IS NOT SQL;\n")
        con = db.connect(self.f)
        with self.assertRaises(sqlite3.Error):
            db.migrate(con, folder)
        self.assertNotIn("0099_bad.sql", {r[0] for r in con.execute("SELECT name FROM schema_migrations")})


class PinAgain(unittest.TestCase):
    def run_all(self, *calls):
        con = db.migrate(db.connect())
        fill(con)
        for n, a in enumerate(calls):
            self.assertEqual(cli.main(list(a), con=con, engine=XE, out=lambda s: None, now=1_700_100_000 + n), 0, a)
        return con, json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]

    P = ("correct", "1500", "3", "--reason", "keep", "--by", "w", "--pin", "--expires", "4000000000", "--apply")
    U = ("unpin", "1500", "--reason", "r", "--by", "w", "--apply")

    def test_pin_unpin_pin_is_pinned_and_unpin_again_is_not(self):
        self.assertIsNotNone(self.run_all(self.P, self.U, self.P)[1]["pinned"])
        self.assertIsNone(self.run_all(self.P, self.U, self.P, self.U)[1]["pinned"])

    def test_a_real_retry_still_writes_nothing(self):
        con, s = self.run_all(self.P, self.P, self.P)
        self.assertEqual(con.execute("SELECT count(*) FROM events WHERE order_ref LIKE 'CLI-%'").fetchone()[0], 1)
        con, s = self.run_all(self.P, self.U, self.U)
        self.assertEqual(con.execute("SELECT count(*) FROM events WHERE order_ref LIKE 'CLI-%'").fetchone()[0], 2)

    def test_owner_a_b_a_ends_at_a(self):
        o = lambda w: ("own", "1500", w, "--by", "x", "--apply")
        con, s = self.run_all(o("cap"), o("banner"), o("cap"))
        self.assertEqual(s["owner"], "cap")


if __name__ == "__main__":
    unittest.main()
