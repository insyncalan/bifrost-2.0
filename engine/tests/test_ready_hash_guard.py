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


class SeedStageNeedsBody(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "l.sqlite")
        con = fresh(self.path)
        cutover.run(con, [{"ticket": t, "title": "r", "old_merged": False} for t in ("201", "202", "203")], 1000)
        con.close()
        self.items = [{"type": "Issue", "content": {"number": int(t), "type": "Issue", "repository": seed_stage.PLAN_REPO}, "status": "7 Merged"} for t in ("201", "202", "203")]

    def run_cli(self, bodies):
        for n, data in (("items.json", self.items), ("bodies.json", bodies)):
            json.dump(data, open(os.path.join(self.d, n), "w"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = seed_stage.main(["--db", self.path, "--items", os.path.join(self.d, "items.json"), "--bodies", os.path.join(self.d, "bodies.json"), "--ts", "2000", "--apply"])
        return code, json.loads(out.getvalue())

    def test_a_ticket_with_no_body_or_no_section_is_not_checked_others_continue_exit_nonzero(self):
        code, rep = self.run_cli({"201": GOOD, "202": "no section"})
        self.assertEqual(code, 1)
        con = db.connect(self.path)
        st = {r["ticket"]: r["stage"] for r in con.execute("SELECT ticket, stage FROM ticket_state")}
        hashes = [json.loads(r["body"]).get("body_hash") for r in con.execute("SELECT body FROM event_log WHERE kind = 'READY_CHECK_PASSED'")]
        con.close()
        self.assertEqual((st["201"], st["202"], st["203"]), (5, 0, 0))
        self.assertEqual(hashes, [H])
        text = json.dumps(rep)
        self.assertTrue(all(w.startswith("not checked: no body, no hash") for _, w in rep["not_checked"]), text)
        self.assertEqual(sorted(t for t, _ in rep["not_checked"]), ["202", "203"])

    def test_every_ticket_with_a_body_exits_zero(self):
        code, rep = self.run_cli({"201": GOOD, "202": GOOD, "203": GOOD})
        self.assertEqual((code, rep["not_checked"]), (0, []))

    def test_run_itself_never_writes_a_hashless_ready_event(self):
        con = db.migrate(db.connect())
        cutover.run(con, [{"ticket": "9", "title": "r", "old_merged": False}], 1000)
        out = seed_stage.run(con, [("9", 1, "1 Ready for Build")], 2000, {})
        self.assertEqual(out["moved"], 0)
        self.assertIn("body_hash", out["refused"][0][2])


class BackStepEvidence(BackMove):
    def test_back_step_with_done_check_puts_it_in_the_evidence(self):
        self.ticket_at("1")
        code, lines = bm.run(self.path, TS, "T1", "0", apply=True, done_check="comment 4711")
        self.assertEqual(code, 0, lines)
        con = db.connect(self.path)
        r = con.execute("SELECT kind, evidence FROM event_log ORDER BY seq DESC LIMIT 1").fetchone()
        con.close()
        sid = "T1:BODY_CHANGED:%d" % TS
        self.assertEqual((r["kind"], json.loads(r["evidence"])), ("BODY_CHANGED", {"back_move": sid, "done_check": "comment 4711"}))

    def test_back_step_without_done_check_is_unchanged(self):
        self.ticket_at("1")
        code, lines = bm.run(self.path, TS, "T1", "0", apply=True)
        self.assertEqual(code, 0, lines)
        con = db.connect(self.path)
        ev = json.loads(con.execute("SELECT evidence FROM event_log ORDER BY seq DESC LIMIT 1").fetchone()[0])
        con.close()
        self.assertEqual(ev, {"back_move": "T1:BODY_CHANGED:%d" % TS})

    def test_every_back_step_of_a_chain_carries_it(self):
        self.ticket_at("3")
        code, lines = bm.run(self.path, TS, "T1", "0", apply=True, done_check="dc")
        self.assertEqual(code, 0, lines)
        con = db.connect(self.path)
        evs = [json.loads(r[0]) for r in con.execute("SELECT evidence FROM event_log WHERE source = 'back-move'")]
        con.close()
        self.assertTrue(evs and all(e.get("done_check") == "dc" for e in evs), evs)

    def test_blank_done_check_is_not_written(self):
        self.ticket_at("1")
        bm.run(self.path, TS, "T1", "0", apply=True, done_check="  ")
        con = db.connect(self.path)
        ev = json.loads(con.execute("SELECT evidence FROM event_log ORDER BY seq DESC LIMIT 1").fetchone()[0])
        con.close()
        self.assertNotIn("done_check", ev)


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

    def test_logs_a_truthful_ready_event_with_the_real_hash_and_stays_at_one(self):
        code, lines = self.go({"T1": GOOD})
        self.assertEqual(code, 0, lines)
        self.assertEqual(state_of(self.path), "1")
        rows = self.rows()
        self.assertEqual([r["kind"] for r in rows], ["TICKET_CREATED", "READY_CHECK_PASSED", "READY_CHECK_PASSED"])
        self.assertEqual(rows[2]["stage"], 1)
        self.assertNotIn("BODY_CHANGED", [r["kind"] for r in rows])
        ev = json.loads(rows[2]["body"])
        self.assertEqual(ev["body_hash"], H)
        self.assertEqual(rows[2]["source"], "rederive")
        self.assertEqual(ev["evidence"]["rederive"], "T1:READY_CHECK_PASSED:rederive:5000")
        self.assertEqual(ev["evidence"]["replaces"], "seed-stage:T1:READY_CHECK_PASSED")

    def test_the_hash_now_feeds_the_readers(self):
        from bifrost import feed
        self.go({"T1": GOOD})
        con = db.connect(self.path)
        self.assertEqual(feed.last_body_hash(con, "T1"), H)
        con.close()

    def test_dry_run_writes_nothing(self):
        n = count(self.path)
        code, lines = self.go({"T1": GOOD}, apply=False)
        self.assertEqual((code, count(self.path)), (0, n))
        self.assertIn("dry run", "\n".join(lines))

    def test_no_body_or_failing_lint_or_not_stage_one_is_refused_and_writes_nothing(self):
        n = count(self.path)
        for bodies in ({}, {"T1": BAD}, {"T1": "no section"}):
            code, lines = self.go(bodies)
            self.assertEqual((code, count(self.path)), (1, n), (bodies, lines))
        con = fresh(os.path.join(self.d, "z.sqlite"))
        ledger.submit(con, env("T5", "c", {"type": "TICKET_CREATED"}, 1))
        con.close()
        code, lines = rederive.run(os.path.join(self.d, "z.sqlite"), 5000, "T5", {"T5": GOOD}, apply=True)
        self.assertEqual(code, 1, lines)
        self.assertEqual(rederive.run(self.path, 5000, "T404", {}, apply=True)[0], 2)

    def test_a_ticket_whose_ready_event_has_a_hash_has_nothing_to_do(self):
        self.go({"T1": GOOD})
        n = count(self.path)
        code, lines = rederive.run(self.path, 6000, "T1", {"T1": GOOD}, apply=True)
        self.assertEqual((code, count(self.path)), (0, n), lines)
        self.assertIn("nothing to do", "\n".join(lines))

    def test_repeat_with_the_same_ts_is_a_duplicate(self):
        self.go({"T1": GOOD})
        n = count(self.path)
        self.assertEqual(rederive.run(self.path, 5000, "T1", {"T1": GOOD}, apply=True)[0], 0)
        self.assertEqual(count(self.path), n)


if __name__ == "__main__":
    unittest.main()
