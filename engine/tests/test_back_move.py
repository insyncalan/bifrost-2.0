"""Back-moves: bifrost/back_move.py moves a ticket back to stage 0 or 1 through the real events (PR_REVERTED, QA_FAILED, BUILD_STOPPED, BODY_CHANGED),
the shortest legal chain read from rules/transitions.json, each step one ledger.submit (source back-move, source_id <ticket>:<STEP>:<ts>). Dry run on a copy; --apply only after the copy ends at the target."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from bifrost import back_move as bm
from bifrost import db, ledger

TS = 1_800_000_000
UP = {   # the events that bring a new ticket to each state, in order
    "0": [{"type": "TICKET_CREATED"}],
    "1": [{"type": "READY_CHECK_PASSED", "body_hash": "h0"}],
    "2": [{"type": "BUILD_ENTRY_CHECKED", "result": "pass"}],
    "3": [{"type": "BUILD_EXIT_CHECKED", "result": "pass"}],
    "4": [{"type": "QA_PASSED"}],
    "4R": [{"type": "MERGE_FAILED"}],
}
UP5 = [{"type": "MERGED"}]            # from 4
UP6 = [{"type": "RELEASE_CHECK_PASSED"}]   # from 5


def env(ev, sid, ts, ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


def chain(state):
    base = ["0", "1", "2", "3", "4"]
    if state in base:
        return [e for s in base[:base.index(state) + 1] for e in UP[s]]
    if state == "4R":
        return chain("4") + UP["4R"]
    if state == "5":
        return chain("4") + UP5
    return chain("5") + UP6


def make(path, state, ticket="T1"):
    con = db.migrate(db.connect(path))
    for i, e in enumerate(chain(state), 1):
        got = ledger.submit(con, env(e, "s%d" % i, i, ticket))
        assert got["status"] == "accepted", (e, got)
    return con


def count(path):
    con = db.connect(path)
    try:
        return con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
    finally:
        con.close()


def state_of(path, ticket="T1"):
    con = db.connect(path)
    try:
        s = ledger.load_state(con, ticket)
        return s["state"] if s else None
    finally:
        con.close()


class BackMove(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")

    def ticket_at(self, state):
        make(self.path, state).close()

    def raw(self):
        with open(self.path, "rb") as f:
            return f.read()

    def go(self, to, apply=False, ticket="T1", ts=TS):
        return bm.run(self.path, ts, ticket, to, apply=apply)

    def cli(self, *a):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bm.main(list(a))
        return code, out.getvalue(), err.getvalue()


class Plan(BackMove):
    EXPECT = {   # (from, to) -> the events of the shortest chain, read off rules/transitions.json (T04 1>0, T10 2>1, T16 3>2, T29 5>2)
        ("1", "0"): ["BODY_CHANGED"],
        ("2", "0"): ["BUILD_STOPPED", "BODY_CHANGED"], ("2", "1"): ["BUILD_STOPPED"],
        ("3", "0"): ["QA_FAILED", "BUILD_STOPPED", "BODY_CHANGED"], ("3", "1"): ["QA_FAILED", "BUILD_STOPPED"],
        ("5", "0"): ["PR_REVERTED", "BUILD_STOPPED", "BODY_CHANGED"], ("5", "1"): ["PR_REVERTED", "BUILD_STOPPED"],
    }

    def test_plan_from_each_reachable_stage_matches_the_table(self):
        for (frm, to), events in self.EXPECT.items():
            with self.subTest(frm=frm, to=to):
                got = bm.plan(bm.load_rules(), frm, to)
                self.assertEqual([e for _, e, _ in got], events)
                self.assertEqual(got[0][0], frm)
                self.assertEqual(got[-1][2], to)

    def test_apply_ends_at_the_target_from_each_reachable_stage(self):
        for (frm, to), events in self.EXPECT.items():
            with self.subTest(frm=frm, to=to):
                os.path.exists(self.path) and os.remove(self.path)
                self.ticket_at(frm)
                before = count(self.path)
                code, lines = self.go(to, apply=True)
                self.assertEqual(code, 0, lines)
                self.assertEqual(state_of(self.path), to)
                self.assertEqual(count(self.path), before + len(events))

    def test_no_legal_path_is_refused_with_the_reason(self):
        for frm in ("4", "4R", "6"):        # no row of the four events leaves 4 or 4R; PR_REVERTED at 6 stays at 6 (T34)
            with self.subTest(frm=frm):
                os.path.exists(self.path) and os.remove(self.path)
                self.ticket_at(frm)
                before = count(self.path)
                code, lines = self.go("1", apply=True)
                self.assertEqual(code, 1)
                self.assertIn("no legal path", lines[-1])
                self.assertEqual(count(self.path), before)

    def test_a_forward_target_is_refused(self):
        self.ticket_at("0")
        code, lines = self.go("1", apply=True)
        self.assertEqual(code, 1)
        self.assertEqual(state_of(self.path), "0")

    def test_plan_reads_the_rules_file_not_a_list(self):
        rules = bm.load_rules()
        rules["rows"] = [r for r in rules["rows"] if r["event"] != "BUILD_STOPPED"]
        self.assertIsNone(bm.plan(rules, "2", "1"))
        self.assertIsNone(bm.plan(rules, "5", "1"))


class DryRun(BackMove):
    def test_dry_run_does_not_touch_the_db(self):
        self.ticket_at("3")
        raw, n = self.raw(), count(self.path)
        code, lines = self.go("0")
        self.assertEqual(code, 0, lines)
        self.assertEqual(self.raw(), raw)
        self.assertEqual((count(self.path), state_of(self.path)), (n, "3"))
        self.assertEqual(len(lines), 4)            # three steps and one final line
        self.assertIn("QA_FAILED", lines[0])
        self.assertIn("dry run", lines[-1])

    def test_already_at_target_is_an_empty_plan(self):
        self.ticket_at("1")
        n = count(self.path)
        code, lines = self.go("1", apply=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 1)
        self.assertIn("nothing to do", lines[0])
        self.assertEqual(count(self.path), n)

    def test_missing_ticket_is_exit_2(self):
        self.ticket_at("3")
        self.assertEqual(self.go("0", ticket="NOPE")[0], 2)
        self.assertEqual(self.cli("--db", self.path, "--ts", "5", "--ticket", "NOPE", "--to", "0")[0], 2)

    def test_bad_input_is_exit_2(self):
        self.assertEqual(self.cli("--db", os.path.join(self.d, "none.db"), "--ts", "5", "--ticket", "T1", "--to", "0")[0], 2)
        self.assertFalse(os.path.exists(os.path.join(self.d, "none.db")))
        self.ticket_at("3")
        self.assertEqual(self.cli("--db", self.path, "--ts", "0", "--ticket", "T1", "--to", "0")[0], 2)
        self.assertEqual(self.cli("--db", self.path, "--ts", "x", "--ticket", "T1", "--to", "0")[0], 2)
        self.assertEqual(self.cli("--db", self.path, "--ts", "5", "--ticket", "T1", "--to", "2")[0], 2)


class Apply(BackMove):
    def test_source_and_source_id(self):
        self.ticket_at("3")
        self.assertEqual(self.go("0", apply=True)[0], 0)
        con = db.connect(self.path)
        rows = con.execute("SELECT source, source_id, event_id, kind, stage FROM event_log WHERE source = 'back-move' ORDER BY seq").fetchall()
        con.close()
        self.assertEqual([tuple(r) for r in rows], [
            ("back-move", "T1:QA_FAILED:%d" % TS, "back-move:T1:QA_FAILED:%d" % TS, "QA_FAILED", 2),
            ("back-move", "T1:BUILD_STOPPED:%d" % TS, "back-move:T1:BUILD_STOPPED:%d" % TS, "BUILD_STOPPED", 1),
            ("back-move", "T1:BODY_CHANGED:%d" % TS, "back-move:T1:BODY_CHANGED:%d" % TS, "BODY_CHANGED", 0)])

    def test_second_apply_writes_nothing(self):
        self.ticket_at("3")
        self.go("0", apply=True)
        n = count(self.path)
        code, lines = self.go("0", apply=True)
        self.assertEqual((code, count(self.path)), (0, n))

    def test_repeated_step_ids_are_duplicates_and_refused(self):
        """The ticket went forward again after the back-move; the same ts gives the same ids: duplicates, so the copy does not reach the target and nothing is written."""
        self.ticket_at("3")
        self.go("1", apply=True)
        con = db.connect(self.path)
        for i, e in enumerate(UP["2"] + UP["3"], 1):
            self.assertEqual(ledger.submit(con, env(e, "again%d" % i, TS + i))["status"], "accepted")
        con.close()
        n = count(self.path)
        code, lines = self.go("1", apply=True)
        self.assertEqual(code, 1)
        self.assertIn("duplicate", "\n".join(lines))
        self.assertEqual((count(self.path), state_of(self.path)), (n, "3"))

    def test_apply_refuses_when_the_copy_does_not_end_at_the_target(self):
        self.ticket_at("3")
        n = count(self.path)
        real = ledger.submit

        def stuck(con, e, now=1):          # a ledger that accepts but never moves the ticket
            return {"status": "duplicate", "seq": 1}
        bm.ledger.submit = stuck
        try:
            code, lines = self.go("0", apply=True)
        finally:
            bm.ledger.submit = real
        self.assertEqual(code, 1)
        self.assertEqual((count(self.path), state_of(self.path)), (n, "3"))

    def test_cli_apply_and_dry_run(self):
        self.ticket_at("5")
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "1")
        self.assertEqual((code, state_of(self.path)), (0, "5"))
        self.assertIn("PR_REVERTED", out)
        code, out, _ = self.cli("--db", self.path, "--ts", str(TS), "--ticket", "T1", "--to", "1", "--apply")
        self.assertEqual((code, state_of(self.path)), (0, "1"))
        self.assertIn("applied", out.splitlines()[-1])


class PrRevertedGuards(BackMove):
    def test_pr_reverted_at_5_needs_nothing_but_the_type_and_at_6_does_not_move(self):
        rules = bm.load_rules()
        rows = [r for r in rules["rows"] if r["event"] == "PR_REVERTED"]
        self.assertEqual([(r["from"], r["to"], r["when"], r["ctx"]) for r in rows], [(["5"], "2", {}, {}), (["6"], "6", {}, {})])

    def test_the_event_carries_no_invented_fact(self):
        self.ticket_at("5")
        self.go("1", apply=True)
        con = db.connect(self.path)
        body = json.loads(con.execute("SELECT body FROM event_log WHERE kind = 'PR_REVERTED'").fetchone()[0])
        con.close()
        self.assertEqual(set(body), {"type", "evidence"})
        self.assertEqual(body["evidence"], {"back_move": "T1:PR_REVERTED:%d" % TS})


if __name__ == "__main__":
    unittest.main()
