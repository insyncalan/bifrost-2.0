"""Row 2041 defect D1: a one-role writer must not accept a typed role that disagrees with it (a forgery); an absent role is filled with the writer's role."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, ledger  # noqa: E402


def env(sid, role, ticket="F1", ts=10):
    e = {"ticket": ticket, "source": "gh", "source_id": sid, "event": {"type": "TICKET_CREATED"}, "actor": "x", "ts": ts}
    if role != "<absent>":
        e["role"] = role
    return e


def count(con, table):
    return con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]


class ForgedRole(unittest.TestCase):
    def test_forged_role_is_rejected_and_recorded_as_typed(self):
        for i, (writer, typed) in enumerate([("Jarvis", "Alan"), ("Jarvis", "Dum-E"), ("Alan", "Engine"), ("Alan", "Dum-E"), ("Builder", "Alan"), ("Wanda", "Jarvis")]):
            with self.subTest(writer=writer, typed=typed):
                con = db.migrate(db.connect())
                got = ledger.submit(con, env("s%d" % i, typed), writer=writer)
                self.assertEqual(got["status"], "rejected", got)
                self.assertIn("is not allowed for writer " + writer, got["reason"])
                self.assertEqual(count(con, "event_log"), 0)
                self.assertEqual(json.loads(con.execute("SELECT payload FROM rejected WHERE id = ?", (got["rejected_id"],)).fetchone()[0])["role"], typed)

    def test_matching_role_is_accepted(self):
        con = db.migrate(db.connect())
        for w in ("Alan", "Jarvis", "Wanda", "Builder", "Reader", "Merge specialist"):
            self.assertEqual(ledger.submit(con, env("m" + w, w, ticket="M" + w), writer=w)["status"], "accepted", w)

    def test_absent_role_is_filled_with_the_writer_role(self):
        con = db.migrate(db.connect())
        self.assertEqual(ledger.submit(con, env("a1", "<absent>"), writer="Jarvis")["status"], "accepted")
        self.assertEqual(con.execute("SELECT role FROM event_log").fetchone()[0], "Jarvis")

    def test_none_role_is_filled_with_the_writer_role(self):
        # a role that is explicitly None counts as missing
        con = db.migrate(db.connect())
        e = dict(env("a2", "<absent>"), role=None)
        self.assertEqual(ledger.submit(con, e, writer="Alan")["status"], "accepted")
        self.assertEqual(con.execute("SELECT role FROM event_log").fetchone()[0], "Alan")

    def test_retry_with_other_typed_role_is_not_a_duplicate(self):
        con = db.migrate(db.connect())
        self.assertEqual(ledger.submit(con, env("r1", "Jarvis"), writer="Jarvis")["status"], "accepted")
        self.assertEqual(ledger.submit(con, env("r1", "Alan"), writer="Jarvis")["status"], "rejected")
        self.assertEqual(count(con, "event_log"), 1)

    def test_dume_multi_role_unchanged(self):
        con = db.migrate(db.connect())
        self.assertEqual(ledger.submit(con, env("d1", "Engine"), writer="Dum-E")["status"], "accepted")
        got = ledger.submit(con, env("d2", "Alan", ticket="F2"), writer="Dum-E")
        self.assertEqual(got["status"], "rejected")
        self.assertEqual(ledger.submit(con, env("d3", "<absent>", ticket="F3"), writer="Dum-E")["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
