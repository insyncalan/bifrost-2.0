"""W5-5b-2: tools/qa_submit.py submits each QA result line to the ledger as QA_CHECK_RESULT (one line, one submit, source_id <check>:<head8>:<run_id>, role Dum-E) and then computes
the verdict from the ledger's own results on the ticket's current head: QA_PASSED when every required check passed on it, QA_FAILED when one failed, nothing while one is owed."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import qa_submit as q  # noqa: E402
from bifrost import db, ledger  # noqa: E402

HEAD, HEAD2 = "a" * 40, "b" * 40
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}


def line(check, res="pass", head=HEAD, run="1", at=1700000100):
    return {"check": check, "head": head, "result": res, "run_id": run, "finished_at": at}


def env(ev, sid, ts, ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


def qa_ticket(path, head=HEAD):
    """A ledger file with ticket T1 in state 3 (QA) on `head`."""
    con = db.migrate(db.connect(path))
    for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"},
                           {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": head}), 1):
        assert ledger.submit(con, env(e, "s%d" % i, i))["status"] == "accepted"
    return con


class Submit(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        self.con = qa_ticket(self.path)

    def run_q(self, lines, need=NEED, apply=True, ticket="T1"):
        return q.run(self.path, {"ticket": ticket, "need": need, "lines": lines}, apply=apply, now=2000)

    def stage(self):
        return self.con.execute("SELECT stage FROM ticket_state WHERE ticket = 'T1'").fetchone()[0]

    def test_every_required_check_passing_on_the_current_head_gives_qa_passed(self):
        out = self.run_q([line("test_honesty"), line("scope"), line("ci", run="9")])
        self.assertEqual((out["verdict"], out["refused"]), ("QA_PASSED", []))
        self.assertEqual(self.stage(), 4)
        rows = self.con.execute("SELECT source_id, role, head FROM event_log WHERE kind = 'QA_CHECK_RESULT' ORDER BY seq").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("test_honesty:aaaaaaaa:1", "Dum-E", HEAD), ("scope:aaaaaaaa:1", "Dum-E", HEAD), ("ci:aaaaaaaa:9", "Dum-E", HEAD)])
        ev = json.loads(self.con.execute("SELECT body FROM event_log WHERE kind = 'QA_PASSED'").fetchone()[0])
        self.assertEqual((ev["head"], len(ev["evidence"]["results"])), (HEAD, 3))

    def test_one_failed_check_gives_qa_failed_and_the_ticket_goes_back_to_build(self):
        out = self.run_q([line("test_honesty"), line("scope", "fail"), line("ci")])
        self.assertEqual(out["verdict"], "QA_FAILED")
        self.assertEqual(self.stage(), 2)

    def test_an_owed_check_or_a_not_checked_ci_gives_no_verdict(self):
        self.assertIsNone(self.run_q([line("test_honesty"), line("scope")])["verdict"])
        self.assertIsNone(self.run_q([line("ci", "not checked")])["verdict"])
        self.assertEqual(self.stage(), 3)

    def test_a_result_of_an_old_head_never_gives_a_verdict_for_the_new_head(self):
        self.assertEqual(ledger.submit(self.con, env({"type": "HEAD_CHANGED", "head": HEAD2}, "h2", 40))["status"], "accepted")
        out = self.run_q([line("test_honesty"), line("scope"), line("ci")])
        self.assertIsNone(out["verdict"])
        self.assertEqual(self.stage(), 3)
        out = self.run_q([line("test_honesty", head=HEAD2), line("scope", head=HEAD2), line("ci", head=HEAD2)])
        self.assertEqual(out["verdict"], "QA_PASSED")

    def test_the_same_line_twice_is_one_event_and_the_verdict_is_made_once(self):
        lines = [line("test_honesty"), line("scope"), line("ci")]
        self.run_q(lines)
        n = self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        again = self.run_q(lines)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        self.assertEqual(again["duplicates"], 3)

    def test_a_refused_line_is_reported_and_the_rest_still_go_in(self):
        out = self.run_q([line("test_honesty", head="abc"), line("scope")])
        self.assertEqual(len(out["refused"]), 1)
        self.assertEqual(out["submitted"], 1)

    def test_a_dry_run_changes_nothing(self):
        self.con.close()
        before = hashlib.md5(Path(self.path).read_bytes()).hexdigest()
        out = self.run_q([line("test_honesty"), line("scope"), line("ci")], apply=False)
        self.assertEqual((out["verdict"], out["applied"]), ("QA_PASSED", False))
        self.assertEqual(hashlib.md5(Path(self.path).read_bytes()).hexdigest(), before)


class FailClosed(Submit):
    """A verdict made from nothing is never a pass: an empty or short need gives no verdict (qa.verdict) and no order (qa_submit)."""

    def test_verdict_of_an_empty_or_short_need_is_none(self):
        from bifrost import qa
        by = {HEAD: {"ci": "pass", "scope": "pass", "test_honesty": "pass"}}
        self.assertIsNone(qa.verdict({}, {}, HEAD))
        self.assertIsNone(qa.verdict({}, by, HEAD))
        for short in ({"test_honesty": True, "scope": True}, {"test_honesty": True, "scope": True, "ci": False}, {"scope": True, "ci": True}):
            with self.subTest(need=short):
                self.assertIsNone(qa.verdict(short, by, HEAD))
        self.assertEqual(qa.verdict(NEED, by, HEAD), "QA_PASSED")

    def test_an_order_with_no_need_or_a_short_or_non_boolean_need_is_refused_and_nothing_is_written(self):
        n = self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        bad = [{}, {"ci": True}, dict(NEED, ci=False), dict(NEED, scope="yes"), dict(NEED, read="no"), dict(NEED, by_eye=None), {k: v for k, v in NEED.items() if k != "scope"}]
        for need in bad:
            with self.subTest(need=need):
                with self.assertRaises(ValueError):
                    self.run_q([line("test_honesty"), line("scope"), line("ci")], need=need)
        with self.assertRaises(ValueError):
            self.run_q([], need={})
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)
        self.assertEqual(self.stage(), 3)


class Command(unittest.TestCase):
    def main(self, order, *extra):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.db")
            qa_ticket(path).close()
            op = os.path.join(d, "order.json")
            if order is not None:
                Path(op).write_text(order if isinstance(order, str) else json.dumps(order))
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                from tests.test_g11_qa_feed import DIFF, facts, row
                tf = os.path.join(d, "ticket.json")
                Path(tf).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts(risk="none")}))
                code = q.main([op, "--db", path, "--ticket-facts", tf, *extra], numstat=lambda r, b, h: DIFF["tools/x.py"], merge_base=lambda r, h: "c" * 40)
            return code, out.getvalue()

    def test_an_engine_failure_or_a_conflict_is_exit_2_not_checked_never_a_traceback(self):
        import unittest.mock
        from bifrost.decide import EngineError
        good = {"ticket": "T1", "need": NEED, "lines": [line("ci")]}
        for exc in (EngineError("boom"), ledger.Conflict("another event came in")):
            with self.subTest(exc=type(exc).__name__), unittest.mock.patch.object(q, "run", side_effect=exc):
                self.assertEqual(self.main(good, "--apply")[0], 2)

    def test_exit_codes(self):
        good = {"ticket": "T1", "need": NEED, "lines": [line("test_honesty"), line("scope"), line("ci")]}
        self.assertEqual(self.main(good, "--apply")[0], 0)
        self.assertIn("QA_PASSED", self.main(good)[1])
        self.assertEqual(self.main(dict(good, lines=[line("ci", head="x")]), "--apply")[0], 1)
        self.assertEqual(self.main("not json")[0], 2)
        self.assertEqual(self.main(None)[0], 2)
        self.assertEqual(self.main(dict(good, need=None), "--apply")[0], 2)
        self.assertEqual(self.main(dict(good, need={}, lines=[]), "--apply")[0], 2)


if __name__ == "__main__":
    unittest.main()
