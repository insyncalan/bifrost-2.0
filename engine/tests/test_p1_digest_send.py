"""Row 1896: the digest sender (AP1 to AP8). The sender is a fake; a live send is NOT CHECKED."""
import ast
import os
import unittest

from bifrost import db, digest_send, entry_check, notifier, pickup

NOW = 1_800_000_000
DL = "DL-1"
GOT = {"failing": [{"check": "lint", "why": "x"}, {"check": "files_on_main", "why": "y"}]}
PLAN = {"entries": [], "shortfall": [("T1", 7, 3, "the queue is empty"), ("T2", None, None, "not checked: the Build count of this lead was not read")]}
ENTRY = ("1896", GOT)


class Sender:
    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    def __call__(self, to, text, key):
        if to in self.fail:
            raise ConnectionError("down")
        self.sent.append((to, text, key))


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def rows(self):
        return self.con.execute("SELECT 1 FROM outbox").fetchall()


class Dry(Base):
    def test_the_default_call_sends_and_writes_nothing(self):
        out = digest_send.send_digest(DL, NOW, entry=ENTRY, plan=PLAN, con=self.con, sender=Sender(fail=(notifier.ESCALATE_TO[0],)))
        self.assertTrue(out["dry"])
        self.assertEqual(len(out["messages"]), 4)
        self.assertEqual(out["sent"], [])
        self.assertEqual(self.rows(), [])


class Refused(Base):
    def test_a_live_call_without_con_or_sender_is_refused_before_any_send(self):
        s = Sender()
        with self.assertRaises(ValueError):
            digest_send.send_digest(DL, NOW, entry=ENTRY, con=None, sender=s, dry=False)
        with self.assertRaises(ValueError):
            digest_send.send_digest(DL, NOW, entry=ENTRY, con=self.con, sender=None, dry=False)
        self.assertEqual((s.sent, self.rows()), ([], []))

    def test_a_blank_deadline_is_refused_dry_and_live(self):
        s = Sender()
        for bad in (None, "", "  "):
            for dry in (True, False):
                with self.assertRaises(ValueError):
                    digest_send.send_digest(bad, NOW, entry=ENTRY, con=self.con, sender=s, dry=dry)
        self.assertEqual((s.sent, self.rows()), ([], []))

    def test_the_recipient_is_the_notifier_first_escalation_name(self):
        self.assertEqual(digest_send.RECIPIENT, notifier.ESCALATE_TO[0])


class Entry(Base):
    def test_each_entry_line_is_one_notify_to_jarvis(self):
        s = Sender()
        out = digest_send.send_digest(DL, NOW, entry=ENTRY, con=self.con, sender=s, dry=False)
        self.assertEqual([x["status"] for x in out["sent"]], ["sent", "sent"])
        self.assertEqual([t for to, t, _ in s.sent if to == notifier.ESCALATE_TO[0]], out["messages"])
        self.assertEqual(len(s.sent), len(entry_check.digest_lines(*ENTRY)))


class Pickup(Base):
    def test_each_pickup_line_is_one_notify_to_jarvis(self):
        s = Sender()
        digest_send.send_digest(DL, NOW, plan=PLAN, con=self.con, sender=s, dry=False)
        self.assertEqual(len(s.sent), len(pickup.digest_lines(PLAN)))
        self.assertEqual({to for to, _, _ in s.sent}, {notifier.ESCALATE_TO[0]})


class Words(Base):
    def test_the_message_starts_with_the_approved_line(self):
        s = Sender()
        digest_send.send_digest(DL, NOW, entry=ENTRY, plan=PLAN, con=self.con, sender=s, dry=False)
        lines = entry_check.digest_lines(*ENTRY) + pickup.digest_lines(PLAN)
        for (_, text, _), line in zip(s.sent, lines):
            self.assertTrue(text.startswith(line))
            self.assertEqual(text, "%s digest %s" % (line, DL))


class Dedupe(Base):
    def test_the_same_line_twice_in_a_day_is_sent_once(self):
        s = Sender()
        digest_send.send_digest(DL, NOW, plan=PLAN, con=self.con, sender=s, dry=False)
        again = digest_send.send_digest(DL, NOW + 60, plan=PLAN, con=self.con, sender=s, dry=False)
        self.assertEqual(len(s.sent), 2)
        self.assertEqual([x["status"] for x in again["sent"]], ["duplicate", "duplicate"])


class Failure(Base):
    def test_a_failing_send_does_not_stop_the_other_lines(self):
        calls = []

        def sender(to, text, key):
            calls.append((to, text))
            if "lint" in text and to == notifier.ESCALATE_TO[0]:
                raise ConnectionError("down")

        out = digest_send.send_digest(DL, NOW, entry=ENTRY, con=self.con, sender=sender, dry=False)
        self.assertEqual([x["status"] for x in out["sent"]], ["failed", "sent"])
        self.assertIn(notifier.ESCALATE_TO[1], [to for to, _ in calls])


class Empty(Base):
    def test_no_lines_means_no_send(self):
        s = Sender()
        full = {"entries": [], "shortfall": []}
        out = digest_send.send_digest(DL, NOW, entry=("1896", {"failing": []}), plan=full, con=self.con, sender=s, dry=False)
        self.assertEqual((s.sent, out["sent"], out["messages"]), ([], [], []))


class Source(unittest.TestCase):
    def test_the_sender_imports_no_github_or_network_module(self):
        tree = ast.parse(open(digest_send.__file__, encoding="utf-8").read())
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods |= {(n.module or "") + "." + a.name if n.level == 0 else a.name for a in n.names}
        self.assertEqual(mods, {"entry_check", "notifier", "pickup"})


if __name__ == "__main__":
    unittest.main()
