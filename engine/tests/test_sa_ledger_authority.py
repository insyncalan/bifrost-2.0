"""Row 2041 (Bifrost SA, BIF-02/06/07). AP1, AP2 (identity decides the role), AP3 (db file mode 0600). AP4-AP6 are the tower guard: tower-patch, tested on the fixture (a later commit)."""
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, ledger  # noqa: E402
from bifrost.roles import IDENTITY_ROLES  # noqa: E402


HEAD = "a" * 40


def env(ev, sid, ts, role="Dum-E", ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "x", "role": role, "ts": ts}


def qa():
    return {"type": "QA_CHECK_RESULT", "check": "ci", "head": HEAD, "result": "pass", "run_id": "7", "finished_at": 1700000100}


def ticket_in():
    con = db.migrate(db.connect())
    for i, e in enumerate([{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}], 1):
        assert ledger.submit(con, env(e, "s%d" % i, i))["status"] == "accepted"
    return con


class Authority(unittest.TestCase):
    def test_role_comes_from_the_writer_not_the_envelope(self):
        con = ticket_in()
        got = ledger.submit(con, env({"type": "TICKET_CREATED"}, "r1", 20, role="Alan", ticket="T2"), identity="builder")
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(con.execute("SELECT role FROM event_log WHERE ticket = 'T2'").fetchone()[0], "Builder")      # the "Alan" the caller wrote is ignored
        no_role = env({"type": "TICKET_CREATED"}, "r2", 21, ticket="T3")
        del no_role["role"]
        self.assertEqual(ledger.submit(con, no_role, identity="reader")["status"], "accepted")
        self.assertEqual(con.execute("SELECT role FROM event_log WHERE ticket = 'T3'").fetchone()[0], "Reader")
        n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        for who in ("nobody", "", None, 5):
            with self.subTest(identity=who):
                got = ledger.submit(con, env({"type": "TICKET_CREATED"}, "r3", 22, ticket="T4"), identity=who) if who is not None else ledger.submit(con, env({"type": "TICKET_CREATED"}, "r3", 22, ticket="T4"), identity=None)
                self.assertEqual(got["status"], "rejected")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        got = ledger.submit(con, env({"type": "TICKET_CREATED"}, "r5", 23, role="Boss", ticket="T5"))      # the Dum-E writer (the default) still names a source role, but only a ledger role
        self.assertEqual(got["status"], "rejected")
        self.assertEqual(sorted(IDENTITY_ROLES["dume"]), sorted(ledger.LEDGER_ROLES))

    def test_qa_check_result_needs_the_dume_identity(self):
        con = ticket_in()
        n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        for who in ("builder", "reader", "alan", "nobody"):
            with self.subTest(identity=who):
                self.assertEqual(ledger.submit(con, env(qa(), "q-" + who, 40), identity=who)["status"], "rejected")      # role "Dum-E" typed by the caller does not help
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        self.assertEqual(ledger.submit(con, env(qa(), "q-ok", 41), identity="dume")["status"], "accepted")
        self.assertEqual(ledger.submit(con, env(qa(), "q-ok2", 42, ), identity=ledger.DEFAULT_IDENTITY)["status"], "accepted" if ledger.DEFAULT_IDENTITY == "dume" else "rejected")


class DbMode(unittest.TestCase):
    def test_ledger_db_is_mode_0600(self):
        old = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "ledger.sqlite")
                con = db.migrate(db.connect(p))
                con.close()
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        finally:
            os.umask(old)

    def test_an_existing_db_keeps_its_mode_and_memory_makes_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "old.sqlite")
            open(p, "w").close()
            os.chmod(p, 0o640)
            db.connect(p).close()
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)
            here = os.getcwd()
            os.chdir(d)
            try:
                db.connect().close()
                self.assertEqual(sorted(os.listdir(d)), ["old.sqlite"])
            finally:
                os.chdir(here)


if __name__ == "__main__":
    unittest.main()
