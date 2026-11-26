"""Box 1.11, 26-11 (Hawkeye helper f-1-11): a file saved BEFORE migration 0004 is upgraded by db.migrate itself (not by running 0004 by hand,
as test_work_state_schema_1_11 does) to the ten work-state columns; its rows are kept and read queued, `stage` is unchanged, 0004 is recorded once,
and a second open changes nothing. Both kinds of old file: without schema_migrations (before the version table) and with it listing 0001 to 0003.
LIMIT: scratch files only; the meaning of each work_state is test_work_state_1_12."""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bifrost import db  # noqa: E402

NAMES = ["work_state", "work_state_since", "evidence_at", "hold_by", "hold_why", "hold_release_condition", "hold_since", "waiting_on_target", "waiting_on_since", "waiting_on_set_by"]
WANT = {"stage": 3, "work_state": "queued", "work_state_since": 0, **{c: None for c in NAMES[2:]}}


class AFileSavedBefore0004(unittest.TestCase):
    def saved(self, listed):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "old.db")
        con = db.connect(f)
        names = [m for m in sorted(db.MIGRATIONS.glob("*.sql")) if m.name < "0004"]
        self.assertEqual([m.name[:4] for m in names], ["0001", "0002", "0003"])
        for m in names:
            con.executescript(m.read_text(encoding="utf-8"))
        if listed:
            con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")
            con.executemany("INSERT INTO schema_migrations VALUES (?)", [(m.name,) for m in names])
        self.assertNotIn("work_state", {r[1] for r in con.execute("PRAGMA table_info(tickets)")})
        con.execute("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version) VALUES ('OLD', '{}', 3, '{}', 5, 1)")
        con.commit()
        con.close()
        return f

    def test_migrate_adds_the_ten_columns_keeps_the_row_and_records_0004_once(self):
        for listed in (False, True):
            f = self.saved(listed)
            for n in range(2):
                with self.subTest(listed=listed, open=n):
                    con = db.migrate(db.connect(f))
                    info = {r["name"]: r["type"] for r in con.execute("PRAGMA table_info(tickets)")}
                    self.assertTrue(set(NAMES) <= set(info), sorted(info))
                    self.assertEqual((info["stage"], info["work_state"]), ("INTEGER", "TEXT"))
                    row = dict(con.execute(f"SELECT stage, {', '.join(NAMES)} FROM tickets WHERE ticket='OLD'").fetchone())
                    self.assertEqual(row, WANT)
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM schema_migrations WHERE name='0004_work_state.sql'").fetchone()[0], 1)
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 1)
                    with self.assertRaises(sqlite3.IntegrityError):              # the rules of 0004 came with the columns
                        con.execute("UPDATE tickets SET work_state='sleeping' WHERE ticket='OLD'")
                    with self.assertRaises(sqlite3.IntegrityError):
                        con.execute("UPDATE tickets SET work_state='hold' WHERE ticket='OLD'")
                    con.close()


if __name__ == "__main__":
    unittest.main()
