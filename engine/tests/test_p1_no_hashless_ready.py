"""Row 1805 (plan W10-5, P1): no hashless Ready can be written. AP1 the writer refuses READY_CHECK_PASSED without a body_hash; AP2 it accepts one with the five-item hash;
AP3 audit_ready lists a hashless event until a later event of the same ticket carries a hash. Engine only: no layout, no theme."""
import contextlib
import io
import os
import tempfile
import unittest

from bifrost import audit_ready, ledger, ready
from tests.test_ready_hash_guard import GOOD, env, fresh, hashless_at_one

from bifrost import db


class Writer(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        ledger.submit(self.con, env("T1", "c", {"type": "TICKET_CREATED"}, 1))

    def test_a_ready_event_without_a_hash_is_refused(self):
        for i, ev in enumerate(({"type": "READY_CHECK_PASSED"}, {"type": "READY_CHECK_PASSED", "body_hash": None}, {"type": "READY_CHECK_PASSED", "body_hash": ""})):
            out = ledger.submit(self.con, env("T1", "r%d" % i, ev, 2))
            self.assertEqual(out["status"], "rejected", out)
            self.assertIn("body_hash", out["reason"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'READY_CHECK_PASSED'").fetchone()[0], 0)
        self.assertEqual(ledger.load_state(self.con, "T1")["state"], "0")

    def test_a_ready_event_with_a_hash_is_accepted(self):
        h = ready.five_items_hash(GOOD)
        self.assertTrue(h)
        out = ledger.submit(self.con, env("T1", "r", ready.ready_passed_event(GOOD), 2))
        self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'READY_CHECK_PASSED'").fetchone()[0], 1)
        self.assertEqual(ledger.load_state(self.con, "T1")["state"], "1")


class Audit(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "l.sqlite")

    def run_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = audit_ready.main(["--db", self.path])
        return code, out.getvalue()

    def test_audit_counts_hashless_events_until_replaced(self):
        con = hashless_at_one(self.path, "T1")
        con.close()
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("1 ready events without a body_hash", out)
        con = fresh(self.path)
        out_ev = ledger.submit(con, env("T1", "again", ready.ready_passed_event(GOOD), 9))
        self.assertEqual(out_ev["status"], "accepted", out_ev)
        con.close()
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("0 ready events without a body_hash", out)


if __name__ == "__main__":
    unittest.main()
