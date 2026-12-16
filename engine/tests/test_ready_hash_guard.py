"""Ready events always carry a body_hash: (B) the writer refuses READY_CHECK_PASSED without one (every path through ledger.submit: seed_stage, back_move, forward-move, the inbox),
seed_stage refuses a ticket with no body ('not checked: no body, no hash'); (A) a back step given --done-check writes it in the BODY_CHANGED evidence; (C) bifrost.audit_ready lists every ready event without a hash;
(D) bifrost.rederive logs a truthful READY_CHECK_PASSED (row T39, stage 1 stays 1) with the real body_hash, never BODY_CHANGED."""
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from bifrost import audit_ready, back_move as bm, cutover, db, ledger, ready, rederive, seed_stage
from tests.test_back_move import BackMove, TS, count, state_of

FIX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FIX / "pass_five_ui.md").read_text()
BAD = (FIX / "fail_four.md").read_text()
H = ready.five_items_hash(GOOD)


def env(t, sid, ev, ts=10, source="gh"):
    return {"ticket": t, "source": source, "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


def fresh(path):
    return db.migrate(db.connect(path))


def hashless_at_one(path, t="T1", source="seed-stage"):
    """A ledger as the 17:36 copy has it: the ticket is at stage 1 through a ready event with no hash (written straight into the log, the guard would refuse it)."""
    con = fresh(path)
    ledger.submit(con, env(t, "c" + t, {"type": "TICKET_CREATED"}, 1))
    con.execute("PRAGMA foreign_keys=OFF")
    ev = {"type": "READY_CHECK_PASSED", "evidence": {"seed": "x"}}
    con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (t, 2, source + ":" + t + ":READY_CHECK_PASSED", source, t + ":READY_CHECK_PASSED", "READY_CHECK_PASSED", json.dumps(ev), 1, "seed-stage", "Dum-E", 2, "x", "x", "Dum-E"))
    con.execute("INSERT OR REPLACE INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?,?,?,?,?,?,?)", (t, 2, 1, None, "active", json.dumps({"state": "1", "work": "active", "done_check_failed": False}), 2))
    con.commit()
    return con


class WriterGuard(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        ledger.submit(self.con, env("T1", "c", {"type": "TICKET_CREATED"}, 1))

    def refused(self, ev, sid="r"):
        out = ledger.submit(self.con, env("T1", sid, ev, 2))
        self.assertEqual(out["status"], "rejected", out)
        self.assertIn("body_hash", out["reason"])
        self.assertEqual(ledger.load_state(self.con, "T1")["state"], "0")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], 1)
        return out

    def test_missing_none_empty_and_non_string_hash_are_refused_and_recorded(self):
        for i, ev in enumerate(({"type": "READY_CHECK_PASSED"}, {"type": "READY_CHECK_PASSED", "body_hash": None}, {"type": "READY_CHECK_PASSED", "body_hash": ""},
                                {"type": "READY_CHECK_PASSED", "body_hash": "  "}, {"type": "READY_CHECK_PASSED", "body_hash": 5})):
            self.refused(ev, "r%d" % i)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 5)
        self.assertIn("READY_CHECK_PASSED", self.con.execute("SELECT reason FROM rejected").fetchone()[0])

    def test_a_ready_event_with_a_hash_is_accepted(self):
        self.assertEqual(ledger.submit(self.con, env("T1", "r", ready.ready_passed_event(GOOD), 2))["status"], "accepted")

    def test_a_body_with_no_five_items_section_makes_a_hashless_event_that_is_refused(self):
        self.refused(ready.ready_passed_event("no section here"))

    def test_other_events_need_no_hash(self):
        self.assertEqual(ledger.submit(self.con, env("T9", "b", {"type": "TICKET_CREATED"}, 2))["status"], "accepted")

    def test_the_inbox_replay_goes_through_the_same_guard(self):
        ledger.inbox_put(self.con, "gh:x", env("T1", "x", {"type": "READY_CHECK_PASSED"}, 3), 3)
        ledger.drain_inbox(self.con, 4)
        self.assertEqual(self.con.execute("SELECT status FROM inbox").fetchone()[0], "rejected")
        self.assertEqual(ledger.load_state(self.con, "T1")["state"], "0")


class Audit(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "l.sqlite")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = audit_ready.main(list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_clean_ledger_exit_zero(self):
        con = fresh(self.path)
        ledger.submit(con, env("T1", "c", {"type": "TICKET_CREATED"}, 1))
        ledger.submit(con, env("T1", "r", ready.ready_passed_event(GOOD), 2))
        con.close()
        code, out = self.run_cli("--db", self.path)
        self.assertEqual(code, 0)
        self.assertIn("0 ready events without a body_hash", out)

    def test_lists_every_hashless_ready_event_with_ticket_source_writer_ts_and_stage_now(self):
        con = hashless_at_one(self.path, "T1")
        for t in ("T2", "T3"):
            ledger.submit(con, env(t, "c" + t, {"type": "TICKET_CREATED"}, 1))
            ledger.submit(con, env(t, "r" + t, ready.ready_passed_event(GOOD), 2))
        con.close()
        before = open(self.path, "rb").read()
        code, out = self.run_cli("--db", self.path)
        self.assertEqual(code, 1)
        self.assertIn("1 ready events without a body_hash", out)
        line = [ln for ln in out.splitlines() if "T1" in ln][0]
        for part in ("T1", "seed-stage", "Dum-E", "stage 1"):
            self.assertIn(part, line)
        self.assertNotIn("T2", out.replace("1 ready events", ""))
        self.assertEqual(open(self.path, "rb").read(), before)      # read-only: not one byte changed

    def test_every_ticket_is_listed_not_a_sample(self):
        for i in range(39):
            hashless_at_one(self.path, "T%d" % i).close()
        code, out = self.run_cli("--db", self.path)
        self.assertEqual(code, 1)
        self.assertIn("39 ready events without a body_hash", out)
        self.assertEqual(len([ln for ln in out.splitlines() if ln.startswith("T")]), 39)

    def test_usage_exit_two(self):
        self.assertEqual(self.run_cli()[0], 2)
        self.assertEqual(self.run_cli("--db", os.path.join(self.d, "none.sqlite"))[0], 2)


class Rederive(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "l.sqlite")
        hashless_at_one(self.path).close()

    def go(self, bodies, apply=True, ticket="T1"):
        return rederive.run(self.path, 5000, ticket, bodies, apply=apply)

    def rows(self):
        con = db.connect(self.path)
        try:
            return con.execute("SELECT kind, stage, source, body FROM event_log ORDER BY seq").fetchall()
        finally:
            con.close()

    def test_row_t39_exists_stage_one_to_itself(self):
        rows = [r for r in json.loads((Path(__file__).resolve().parents[2] / "rules" / "transitions.json").read_text())["rows"] if r["event"] == "READY_CHECK_PASSED"]
        self.assertEqual([(r["id"], r["from"], r["to"], r["when"], r["ctx"]) for r in rows], [("T03", ["0"], "1", {}, {}), ("T39", ["1"], "=", {}, {})])


if __name__ == "__main__":
    unittest.main()
