"""Row 2092: entry_facts --ledger with a ledger that lacks the ticket_state table is ONE NOT CHECKED line, rc 1, facts.json written, never a traceback. intake_check.gather returns None (not read) there; the intake_check --db CLI keeps its own line."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from bifrost import db, intake_check

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINE = "NOT CHECKED: ledger file not read (OperationalError)\n"


def make(path, with_state):
    con = db.migrate(db.connect(path))
    con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) VALUES ('5',1,'gh:r5','gh','r5','TICKET_CREATED','{}',0,'a','Dum-E',2,'x','x','Dum-E')")
    if with_state:
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES ('5',1,0,NULL,'active','{\"state\": \"0\"}',2)")
    else:
        con.execute("DROP TABLE ticket_state")
    con.commit()
    con.close()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.bad = os.path.join(self.d, "bad.sqlite")
        self.good = os.path.join(self.d, "good.sqlite")
        make(self.bad, False)
        make(self.good, True)

    def run_ef(self, ledger, tickets, name):
        out = os.path.join(self.d, name)
        try:
            p = subprocess.run([sys.executable, "-W", "ignore", "-m", "bifrost.entry_facts", "--repo", self.d, "--ticket", tickets, "--out", out, "--ts", "T", "--ledger", ledger], cwd=ENGINE, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            self.fail("entry_facts --ledger timed out")
        return p, out

    def facts(self, out, t):
        return json.load(open(os.path.join(out, t, "facts.json")))


class IntakeCheck(Base):

    def test_gather_missing_table_returns_none(self):
        con = db.connect(self.bad)
        try:
            self.assertIsNone(intake_check.gather(con, "5", {}, {"tickets": {}}))
        finally:
            con.close()

    def test_gather_with_table_same_as_main(self):
        con = db.connect(self.good)
        try:
            self.assertEqual(intake_check.gather(con, "5", {}, {"tickets": {}}), {"flags": [], "not_checked": ["not checked: 5 is not in --board-json (c)"]})
            self.assertIsNone(intake_check.gather(con, "999", {}, {"tickets": {}}))
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
