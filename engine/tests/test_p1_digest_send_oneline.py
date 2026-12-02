"""Row 1896 follow-up: a digest message is ONE line. A lead name or a reason that holds a line break must not make a message of two lines.
Fakes only; no live send."""
import unittest

from bifrost import db, digest_send

NOW = 1_800_000_000
DL = "DL-1"
BAD_PLAN = {"entries": [], "shortfall": [("Lead\nA", 7, 3, "the queue\r\nis empty"), ("LeadB\t", 2, 1, "two  spaces\tand a tab")]}
GOOD_PLAN = {"entries": [], "shortfall": [("LeadA", 7, 3, "the queue is empty")]}
BREAKS = ("\n", "\r", "\t", "\x0b", "\x0c", " ", " ", "\x85")


class Sender:
    def __init__(self):
        self.sent = []

    def __call__(self, to, text, key):
        self.sent.append((to, text, key))


class OneLine(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def test_a_dry_message_never_holds_a_line_break(self):
        out = digest_send.send_digest(DL, NOW, plan=BAD_PLAN)
        self.assertEqual(len(out["messages"]), 2)
        for m in out["messages"]:
            self.assertFalse(any(b in m for b in BREAKS), repr(m))

    def test_a_live_message_never_holds_a_line_break_and_goes_once_per_line(self):
        s = Sender()
        out = digest_send.send_digest(DL, NOW, plan=BAD_PLAN, con=self.con, sender=s, dry=False)
        self.assertEqual([x["status"] for x in out["sent"]], ["sent", "sent"])
        self.assertEqual(len(s.sent), 2)
        for _to, text, _key in s.sent:
            self.assertFalse(any(b in text for b in BREAKS), repr(text))
        self.assertEqual([t for _to, t, _k in s.sent], out["messages"])

    def test_the_words_of_an_approved_line_are_unchanged(self):
        out = digest_send.send_digest(DL, NOW, plan=GOOD_PLAN)
        self.assertEqual(out["messages"], ["LeadA: 7 of 10 in Build, short by 3 (the queue is empty) digest DL-1"])

    def test_a_broken_line_and_its_flat_twin_are_one_message_a_day(self):
        s = Sender()
        flat = {"entries": [], "shortfall": [("Lead A", 7, 3, "the queue is empty")]}
        broken = {"entries": [], "shortfall": [("Lead\nA", 7, 3, "the queue\nis empty")]}
        r1 = digest_send.send_digest(DL, NOW, plan=flat, con=self.con, sender=s, dry=False)
        r2 = digest_send.send_digest(DL, NOW, plan=broken, con=self.con, sender=s, dry=False)
        self.assertEqual(([x["status"] for x in r1["sent"]], [x["status"] for x in r2["sent"]]), (["sent"], ["duplicate"]))
        self.assertEqual(len(s.sent), 1)


if __name__ == "__main__":
    unittest.main()
