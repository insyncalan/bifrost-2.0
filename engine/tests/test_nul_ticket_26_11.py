"""Break note 25-11 22:34, open item 2: a NUL character in a ticket is refused, words approved: "ticket cannot be stored (a NUL character)".
The first case is s72's (agents-25-11/s72/build/tests/test_alan_1431_25_11.py, class Nul), copied as it is; the rest are added here.
The refusal is at the door only: a log that already holds such a ticket is rebuilt as before."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, envelope, ledger  # noqa: E402
from xhelpers import POINTS, XE  # noqa: E402

WORDS = "ticket cannot be stored (a NUL character)"


class Nul(unittest.TestCase):
    def test_a_nul_in_a_ticket(self):                                                                  # (s72, as written there)
        con = db.migrate(db.connect())
        env = {"ticket": "15\x00x", "event": {"kind": "CREATED"}, "signed_by": "Head", "order_ref": "o", "ts": 5}
        self.assertEqual(envelope.problems(env), ["ticket cannot be stored (a NUL character)"])
        self.assertEqual(ledger.submit(con, env, XE)["status"], "rejected")
        self.assertEqual(con.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.assertEqual(envelope.problems(dict(env, ticket="15x")), [])


class NulMore(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.good = {"ticket": "15", "event": {"kind": "CREATED", "hash": "h", "points": list(POINTS)}, "signed_by": "Head", "order_ref": "o", "ts": 5}

    def test_anywhere_in_the_ticket_it_lands_in_rejected_with_the_words(self):
        for t in ("15\x00x", "15\x00", "\x00", "\x0015", "a\x00b\x00c"):
            env = dict(self.good, ticket=t)
            r = ledger.submit(self.con, env, XE, now=9)
            row = self.con.execute("SELECT * FROM rejected ORDER BY id DESC LIMIT 1").fetchone()
            self.assertEqual((r["status"], r["rejected_id"], r["reason"]), ("rejected", row["id"], WORDS), repr(t))
            self.assertEqual((row["reason"], row["ts"], json.loads(row["payload"])), (WORDS, 5, env), repr(t))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT count(*) FROM tickets").fetchone()[0], 0)

    def test_envelope_submit_refuses_it_too(self):
        st, rid = envelope.submit(self.con, dict(self.good, ticket="15\x00x"))
        self.assertEqual((st, self.con.execute("SELECT reason FROM rejected WHERE id=?", (rid,)).fetchone()[0]), ("rejected", WORDS))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], 0)

    def test_with_other_problems_each_is_said(self):
        self.assertEqual(envelope.problems(dict(self.good, ticket="1\x002", order_ref="o\x00")), [WORDS, "order_ref cannot be stored (a NUL character)"])

    def test_the_same_ticket_without_it_is_taken(self):
        self.assertEqual(ledger.submit(self.con, self.good, XE)["status"], "accepted")

    def test_a_nul_in_a_text_of_the_event_is_not_this_refusal(self):
        """Inside the event the JSON keeps it as \\u0000; no ruling covers it (not refused here, as before)."""
        self.assertEqual(envelope.problems(dict(self.good, event={"kind": "CREATED", "hash": "a\x00b", "points": list(POINTS)})), [])

    def test_an_old_log_that_holds_one_is_rebuilt_as_before(self):
        db.append_event(self.con, "15\x00x", self.good["event"], "Head", "o", 5)
        db.append_event(self.con, "15", self.good["event"], "Head", "o2", 5)
        before, after = ledger.rebuild(self.con, XE)
        self.assertEqual(sorted(r["ticket"] for r in after), ["15", "15\x00x"])


if __name__ == "__main__":
    unittest.main()
