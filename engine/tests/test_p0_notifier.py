"""1792 P0 C3 piece 1: one send path (AP1, AP2, AP3, AP6). The sender is a fake; a live send is NOT CHECKED."""
import json
import unittest

from bifrost import db, notifier

NOW = 1_800_000_000
FLAG = {"ticket": "1792", "reason": "REASON-X", "lead": "LeadA"}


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

    def rows(self, kind=None):
        q = "SELECT ticket, kind, payload, status FROM outbox" + (" WHERE kind = ?" if kind else "")
        return self.con.execute(q, (kind,) if kind else ()).fetchall()


class Send(Base):
    def test_one_flag_makes_one_message_to_the_lead(self):
        s = Sender()
        notifier.notify(self.con, FLAG, NOW, s, deadline="DL-1")
        self.assertEqual(len(s.sent), 1)
        to, text, _ = s.sent[0]
        self.assertEqual(to, "LeadA")
        self.assertIn("REASON-X", text)
        self.assertIn("1792", text)
        self.assertIn("DL-1", text)

    def test_a_repeated_flag_is_not_sent_twice(self):
        s = Sender()
        notifier.notify(self.con, FLAG, NOW, s)
        again = notifier.notify(self.con, dict(FLAG), NOW + 5, s)
        self.assertEqual(len(s.sent), 1)
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(len(self.rows("NOTIFY")), 1)

    def test_no_lead_sends_no_message(self):
        s = Sender()
        out = notifier.notify(self.con, {"ticket": "1792", "reason": "R"}, NOW, s)
        self.assertEqual(s.sent, [])
        self.assertEqual(out["status"], "no_lead")


class Ledger(Base):
    def test_every_send_leaves_one_ledger_note(self):
        notifier.notify(self.con, FLAG, NOW, Sender())
        rows = self.rows("NOTIFY")
        self.assertEqual(len(rows), 1)
        note = json.loads(rows[0]["payload"])
        self.assertEqual(rows[0]["ticket"], "1792")
        self.assertEqual(note["lead"], "LeadA")
        self.assertEqual(note["reason"], "REASON-X")
        self.assertEqual(rows[0]["status"], "sent")


class Failure(Base):
    def test_a_failed_send_is_escalated(self):
        s = Sender(fail={"LeadA"})
        out = notifier.notify(self.con, FLAG, NOW, s)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(sorted(t for t, _, _ in s.sent), ["Jarvis", "Wanda"])
        self.assertEqual(len(self.rows("NOTIFY_ESCALATION")), 2)
        self.assertEqual([r["status"] for r in self.rows("NOTIFY")], ["pending"])

    def test_a_failed_escalation_stays_pending(self):
        s = Sender(fail={"LeadA", "Jarvis"})
        notifier.notify(self.con, FLAG, NOW, s)
        st = {json.loads(r["payload"])["to"]: r["status"] for r in self.rows("NOTIFY_ESCALATION")}
        self.assertEqual(st, {"Jarvis": "pending", "Wanda": "sent"})


if __name__ == "__main__":
    unittest.main()
