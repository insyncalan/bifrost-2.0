"""Row 2041 (Bifrost SA, BIF-02, BIF-06, BIF-07). AP1, AP2 (identity decides the role), AP3 (db file mode 0600). AP4-AP6 are the tower guard: a separate part (part B)."""
import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, ledger  # noqa: E402
from bifrost.roles import WRITER_ROLES  # noqa: E402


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
        got = ledger.submit(con, env({"type": "TICKET_CREATED"}, "r1", 20, role="Builder", ticket="T2"), writer="Builder")
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(con.execute("SELECT role FROM event_log WHERE ticket = 'T2'").fetchone()[0], "Builder")      # the writer is the role
        no_role = env({"type": "TICKET_CREATED"}, "r2", 21, ticket="T3")
        del no_role["role"]
        self.assertEqual(ledger.submit(con, no_role, writer="Reader")["status"], "accepted")
        self.assertEqual(con.execute("SELECT role FROM event_log WHERE ticket = 'T3'").fetchone()[0], "Reader")
        n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        for who in ("nobody", "", None, 5):
            with self.subTest(writer=who):
                got = ledger.submit(con, env({"type": "TICKET_CREATED"}, "r3", 22, ticket="T4"), writer=who) if who is not None else ledger.submit(con, env({"type": "TICKET_CREATED"}, "r3", 22, ticket="T4"), writer=None)
                self.assertEqual(got["status"], "rejected")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        for typed in ("Boss", "Alan", "Jarvis", "Wanda", "Builder", "Reader", "Merge specialist"):      # a bare submit is the Dum-E writer: it may name a SOURCE role only, a typed human role is refused
            with self.subTest(typed=typed):
                self.assertEqual(ledger.submit(con, env({"type": "TICKET_CREATED"}, "r5", 23, role=typed, ticket="T5"))["status"], "rejected")
        self.assertEqual(ledger.submit(con, env({"type": "TICKET_CREATED"}, "r6", 24, role="GitHub", ticket="T6"))["status"], "accepted")
        self.assertEqual(sorted(set(sum(WRITER_ROLES.values(), ()))), sorted(ledger.LEDGER_ROLES))      # every ledger role has a writer

    def test_qa_check_result_needs_the_dume_identity(self):
        con = ticket_in()
        n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        for who in ("Builder", "Reader", "Alan", "nobody"):
            with self.subTest(writer=who):
                self.assertEqual(ledger.submit(con, env(qa(), "q-" + who, 40), writer=who)["status"], "rejected")      # role "Dum-E" typed by the caller does not help
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        self.assertEqual(ledger.submit(con, env(qa(), "q-ok", 41), writer="Dum-E")["status"], "accepted")
        self.assertEqual(ledger.submit(con, env(qa(), "q-ok2", 42, ), writer=ledger.DEFAULT_WRITER)["status"], "accepted" if ledger.DEFAULT_WRITER == "Dum-E" else "rejected")


    def test_a_qa_check_result_from_another_writer_is_refused_with_no_event_row(self):
        con = ticket_in()
        n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        self.assertEqual(ledger.submit(con, env(qa(), "q-reader", 43), writer="Reader")["status"], "rejected")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)

    def test_rejected_payload_keeps_the_typed_envelope(self):      # finding 3: _with_role rewrote the role before _reject
        con = db.migrate(db.connect())
        bad = env(qa(), "t1", 60, role="Alan", ticket="W3")
        got = ledger.submit(con, bad, writer="Builder")
        self.assertEqual(got["status"], "rejected")
        self.assertEqual(json.loads(con.execute("SELECT payload FROM rejected WHERE id = ?", (got["rejected_id"],)).fetchone()[0])["role"], "Alan")
        ok = env({"type": "TICKET_CREATED"}, "t2", 61, role="Builder", ticket="W4")      # the id/content logic still runs on the writer's role
        self.assertEqual(ledger.submit(con, ok, writer="Builder")["status"], "accepted")
        self.assertEqual(ledger.submit(con, dict(ok, role="Reader"), writer="Builder")["status"], "rejected")
        self.assertEqual(ledger.submit(con, dict(ok, ts=62), writer="Builder")["status"], "rejected")

    def test_pickup_path_submits_the_jarvis_role_as_the_jarvis_writer(self):      # finding 1: _sub used the Dum-E writer for role Jarvis
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import pickup_path
        con = db.migrate(db.connect())
        for i, e in enumerate([{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}], 1):
            self.assertEqual(ledger.submit(con, env(e, "p%d" % i, i, ticket="P1"))["status"], "accepted")
        pk = {"type": "PICKUP_REQUESTED", "by": "Jarvis", "quote": "go", "actor": "Alan", "time": "01-12-2026 10:00", "pr": 1,
              "evidence": {"by": "Jarvis", "quote": "go", "actor": "Alan", "time": "01-12-2026 10:00"}}
        got = pickup_path._sub(con, pickup_path._env("P1", "sid", pk, pickup_path.ACTOR, "Jarvis", 10), 10, writer="Jarvis")
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(con.execute("SELECT role FROM event_log WHERE ticket = 'P1' AND kind = 'PICKUP_REQUESTED'").fetchone()[0], "Jarvis")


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

    def test_wal_and_shm_files_are_not_wider_than_the_db(self):
        old = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "ledger.sqlite")
                con = db.migrate(db.connect(p))
                con.execute("PRAGMA journal_mode = WAL")
                con.execute("CREATE TABLE IF NOT EXISTS z (a)")
                con.execute("INSERT INTO z VALUES (1)")
                side = {f: stat.S_IMODE(os.stat(os.path.join(d, f)).st_mode) for f in os.listdir(d) if f != "ledger.sqlite"}
                con.close()
                self.assertTrue(side, "sqlite made no side file")
                self.assertEqual({f: oct(m) for f, m in side.items() if m != 0o600}, {})
        finally:
            os.umask(old)

    def test_an_existing_wide_db_is_tightened_and_memory_makes_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "old.sqlite")
            open(p, "w").close()
            os.chmod(p, 0o644)
            db.connect(p).close()
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
            here = os.getcwd()
            os.chdir(d)
            try:
                db.connect().close()
                self.assertEqual(sorted(os.listdir(d)), ["old.sqlite"])
            finally:
                os.chdir(here)


if __name__ == "__main__":
    unittest.main()
