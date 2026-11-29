"""audit_ready lists a hashless READY_CHECK_PASSED only while it is the ticket's latest one: a later ready event that carries a body_hash replaced it (the re-derive), so it is no longer a gap."""
import json
import os
import tempfile
import unittest

from bifrost import audit_ready, db


def put(con, ticket, seq, body_hash):
    """Rows are written straight into the log (the ledger refuses a hashless ready event now; old ledgers still hold them)."""
    ev = {"type": "READY_CHECK_PASSED"}
    if body_hash:
        ev["body_hash"] = body_hash
    con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ticket, seq, "seed-stage:%s-%d" % (ticket, seq), "seed-stage", "%s-%d" % (ticket, seq), "READY_CHECK_PASSED", json.dumps(ev), 1, "seed-stage", "Dum-E", seq, "x", "x", "Dum-E"))


class Replaced(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "l.db")
        con = db.migrate(db.connect(self.path))
        con.execute("PRAGMA foreign_keys=OFF")
        put(con, "1", 1, None)          # replaced by a later event that has the hash
        put(con, "1", 2, "h1")
        put(con, "2", 1, None)          # still the latest: a gap
        put(con, "3", 1, "h3")          # hashed, then a later hashless one: the latest is the gap
        put(con, "3", 2, None)
        con.commit()
        con.close()

    def test_a_hashless_event_replaced_by_a_later_hashed_one_is_not_listed(self):
        self.assertEqual(sorted(r[0] for r in audit_ready.find(self.path)), ["2", "3"])

    def test_the_hashless_event_that_is_still_the_latest_is_listed(self):
        rows = {r[0]: r for r in audit_ready.find(self.path)}
        self.assertEqual(len(rows), 2)
        self.assertNotIn("1", rows)

    def test_the_command_counts_only_the_gaps(self):
        self.assertEqual(audit_ready.main(["--db", self.path]), 1)
