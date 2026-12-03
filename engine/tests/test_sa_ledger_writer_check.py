"""Row 2041 (D2): the CHECK list of event_log.writer is exactly the keys of roles.WRITER_ROLES (migration 0009)."""
import os
import re
import sqlite3
import sys
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db  # noqa: E402
from bifrost.roles import WRITER_ROLES  # noqa: E402

SQL = Path(HERE, "..", "migrations", "0009_event_log_writer.sql")


def insert(con, n, writer):
    con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, actor, role, ts, time_dubai, content_sha, writer) "
                "VALUES (?, 1, ?, 'gh', ?, 'K', '{}', 'a', 'r', 1, 't', 'sha', ?)", ("T%d" % n, "gh:s%d" % n, "s%d" % n, writer))


class WriterCheck(unittest.TestCase):
    def test_check_list_is_exactly_the_writer_role_keys(self):
        m = re.search(r"writer\s+TEXT\s+NOT NULL\s+CHECK\s*\(\s*writer\s+IN\s*\(([^)]*)\)", SQL.read_text(encoding="utf-8"))
        self.assertIsNotNone(m)
        self.assertEqual(set(re.findall(r"'([^']*)'", m.group(1))), set(WRITER_ROLES))

    def test_a_source_role_of_dume_is_not_a_writer(self):
        con = db.migrate(db.connect())
        with self.assertRaises(sqlite3.IntegrityError):
            insert(con, 1, "Engine")

    def test_every_key_is_accepted(self):
        con = db.migrate(db.connect())
        for i, w in enumerate(WRITER_ROLES, 1):
            insert(con, i, w)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], len(WRITER_ROLES))


if __name__ == "__main__":
    unittest.main()
