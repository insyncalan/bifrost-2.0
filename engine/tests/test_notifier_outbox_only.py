"""Row 1879: the notifier keeps an outbox-only database (no ticket tables)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import db, notifier  # noqa: E402

NOW = 1_800_000_000


class Sender:
    def __init__(self):
        self.sent = []

    def __call__(self, to, text, key):
        self.sent.append((to, text, key))


def _tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


FLAG = {"ticket": "T-1", "reason": "late", "lead": "Jarvis"}


class OutboxOnly(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.d.name, "notifier.db")

    def tearDown(self):
        self.d.cleanup()

    def test_new_file_has_only_the_outbox_table(self):
        con = notifier.open_outbox(self.path)
        try:
            self.assertEqual(_tables(con), {"outbox"})
            for t in ("tickets", "events", "event_log", "ticket_state", "inbox", "watch_state", "rejected", "rulesets", "pins", "gh_facts"):
                self.assertNotIn(t, _tables(con))
        finally:
            con.close()

    def test_second_open_is_idempotent_and_keeps_rows(self):
        con = notifier.open_outbox(self.path)
        self.assertEqual(notifier.notify(con, FLAG, NOW, Sender(), deadline="d")["status"], "sent")
        con.close()
        con = notifier.open_outbox(self.path)
        try:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
            self.assertNotIn("tickets", _tables(con))
        finally:
            con.close()

    def test_notify_writes_one_row_and_digest_reads_it(self):
        con = notifier.open_outbox(self.path)
        try:
            s = Sender()
            self.assertEqual(notifier.notify(con, {"ticket": "T-2", "reason": "no owner", "lead": None}, NOW, s, deadline="d")["status"], "no_lead")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
            ds = Sender()
            self.assertEqual(notifier.digest(con, NOW + 60, ds)["status"], "sent")
            self.assertIn("T-2", ds.sent[0][1])
        finally:
            con.close()

    def test_old_style_file_with_extra_empty_tables_still_works(self):
        con = db.migrate(db.connect(self.path))
        self.assertIn("tickets", _tables(con))
        con.close()
        con = notifier.open_outbox(self.path)
        try:
            s = Sender()
            self.assertEqual(notifier.notify(con, FLAG, NOW, s, deadline="d")["status"], "sent")
            self.assertEqual(notifier.notify(con, FLAG, NOW, s, deadline="d")["status"], "duplicate")
            ds = Sender()
            notifier.notify(con, {"ticket": "T-3", "reason": "x", "lead": ""}, NOW, s, deadline="d")
            self.assertEqual(notifier.digest(con, NOW + 60, ds)["status"], "sent")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM tickets").fetchone()[0], 0)
        finally:
            con.close()

    def test_daily_cut_alert_makes_an_outbox_only_file(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tower"))
        import daily_cut as dc
        from unittest import mock
        with mock.patch.object(dc, "STATE", self.d.name), mock.patch.object(dc.os.path, "exists", return_value=True), \
                mock.patch.object(dc.subprocess, "run", return_value=mock.Mock(returncode=0)):
            self.assertEqual(dc.alert_jarvis("ERR-X", NOW)["status"], "sent")
        con = notifier.open_outbox(os.path.join(self.d.name, "notifier.db"))
        try:
            self.assertEqual(_tables(con), {"outbox"})
            self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 1)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
