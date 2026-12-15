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




if __name__ == "__main__":
    unittest.main()
