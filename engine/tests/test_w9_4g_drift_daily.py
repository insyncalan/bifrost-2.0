"""W9-4g: tools/drift_daily.py is the daily drift job: it opens the ledger, reads the board, calls drift.run_daily with the closed-by-hand list (ledger ISSUE_CLOSED/ISSUE_REOPENED first, the feed's jsonl as the fallback), prints ONE line.
No --apply = a dry run on a copy: the ledger file is not touched."""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import drift_daily as dd  # noqa: E402
from bifrost import db, ledger  # noqa: E402


def env(ev, sid, ts, ticket):
    return {"ticket": ticket, "source": "github", "source_id": sid, "event": ev, "actor": "someone", "role": "GitHub", "ts": ts}


class Job(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db = os.path.join(self.d.name, "l.db")
        con = db.migrate(db.connect(self.db))
        for t in ("1", "2", "3"):
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):
                ledger.submit(con, env(e, "%s-%d" % (t, i), i, t))
        con.close()
        self.board = os.path.join(self.d.name, "board.json")
        Path(self.board).write_text(json.dumps([{"type": "Issue", "status": "0 Backlog", "release": None, "content": {"repository": "insyncalan/clark-plan", "number": n}} for n in (1, 2, 3)]))

    def go(self, *extra, board=True):
        out = io.StringIO()
        args = ["--db", self.db, "--day", "2026-11-28"] + (["--board-json", self.board] if board else []) + list(extra)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = dd.main(args, read_board=lambda now: None)
        return code, out.getvalue().strip()

    def put(self, ev, sid, ticket, ts=50):
        con = db.connect(self.db)
        ledger.submit(con, env(dict(ev, result="pass", github_fact=True), sid, ts, ticket))
        con.close()

    def orders(self):
        con = db.connect(self.db)
        n = con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key NOT LIKE '%:seq%'").fetchone()[0]
        con.close()
        return n

    def test_a_dry_run_prints_one_line_and_leaves_the_ledger_file_alone(self):
        before = hashlib.md5(Path(self.db).read_bytes()).hexdigest()
        code, line = self.go()
        self.assertEqual((code, line.count("\n")), (0, 0), line)
        self.assertIn("fix=3", line)
        self.assertEqual(hashlib.md5(Path(self.db).read_bytes()).hexdigest(), before)

    def test_apply_orders_the_board_fixes_once_a_day_and_a_hand_closed_ticket_gets_none(self):
        self.put({"type": "ISSUE_CLOSED"}, "c1", "2")
        code, line = self.go("--apply")
        self.assertEqual(code, 0, line)
        self.assertIn("fix=2", line)
        self.assertIn("closed_by_hand=1", line)
        self.assertEqual(self.orders(), 2)
        self.go("--apply")
        self.assertEqual(self.orders(), 2)

    def test_a_reopened_ticket_is_an_ordinary_ticket_again(self):
        self.put({"type": "ISSUE_CLOSED"}, "c1", "2")
        self.put({"type": "ISSUE_REOPENED"}, "r1", "2", ts=60)
        code, line = self.go()
        self.assertIn("closed_by_hand=0", line)
        self.assertIn("fix=3", line)

    def test_the_feed_jsonl_is_the_fallback(self):
        log = os.path.join(self.d.name, "closed-by-hand.jsonl")
        Path(log).write_text(json.dumps({"ticket": "3", "actor": "a", "time": "t", "event_id": "e", "evidence": "u", "seen_ts": 1}) + "\n")
        code, line = self.go("--closed-log", log)
        self.assertEqual(code, 0, line)
        self.assertIn("closed_by_hand=1", line)

    def test_a_closed_log_that_cannot_be_read_is_exit_2_says_not_checked_and_orders_nothing_even_with_apply(self):
        code, line = self.go("--apply", "--closed-log", os.path.join(self.d.name, "nope.jsonl"))
        self.assertEqual(code, 2, line)
        self.assertIn("closed_log=not_read", line)
        self.assertIn("not_checked", line)
        self.assertIn("dry-run", line)
        self.assertEqual(self.orders(), 0)      # no fallback, so a hand-closed ticket might still be ordered a board fix: nothing is written
        self.assertEqual(self.go("--apply")[0], 0)      # no --closed-log given at all: the ledger alone decides, as before

    def test_an_unreadable_ledger_or_board_is_exit_2_not_checked(self):
        code, line = self.go(board=False)      # no board file and the live read gives None
        self.assertEqual(code, 2, line)
        self.assertIn("not_checked", line)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(dd.main(["--db", os.path.join(self.d.name, "none.db"), "--board-json", self.board]), 2)


if __name__ == "__main__":
    unittest.main()
