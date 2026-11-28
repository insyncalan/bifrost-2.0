"""W9-4i: tools/board_apply.py sends the pending BOARD_SET orders through an injected client (fake here; live Dum-E is NOT CHECKED)."""
import contextlib
import datetime
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import board_apply as ba  # noqa: E402
from bifrost import db, ledger  # noqa: E402

OPTS = {"status": {"1 Ready for Build": "opt_ready", "0 Backlog": "opt_backlog"}, "release": {"v1.2": "opt_12", "1.2": "opt_12b"}}
NOW = datetime.datetime(2026, 11, 28, 12, 0, tzinfo=ba.DUBAI)


class Fake:
    def __init__(self, results=None):
        self.calls, self.results = [], list(results or [])

    def __call__(self, op, pl, key):
        self.calls.append((op, pl, key))
        r = self.results.pop(0) if self.results else {"status": "done"}
        if isinstance(r, Exception):
            raise r
        return r


class Writer(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db = os.path.join(d.name, "l.db")
        self.con = db.migrate(db.connect(self.db))
        self.opts = os.path.join(d.name, "o.json")
        Path(self.opts).write_text(json.dumps(OPTS))
        self.board = os.path.join(d.name, "b.json")
        Path(self.board).write_text(json.dumps([{"id": "PVTI_%d" % n, "type": "Issue", "status": "0 Backlog", "content": {"repository": "insyncalan/clark-plan", "number": n}} for n in (1, 2)]))

    def order(self, ticket, field, value, key=None):
        ledger.outbox_put(self.con, ticket, "BOARD_SET", {"field": field, "value": value}, key or "K:%s:%s" % (ticket, field), 1)
        self.con.commit()

    def go(self, client, *extra):
        self.con.commit()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = ba.main(["--db", self.db, "--board-json", self.board, "--status-field", "11", "--release-field", "12", "--options", self.opts] + list(extra), client=client, clock=lambda: NOW)
        return code, out.getvalue().strip()

    def rows(self):
        con = db.connect(self.db)
        r = [tuple(x) for x in con.execute("SELECT idem_key, status, attempts FROM outbox ORDER BY id")]
        con.close()
        return r

    def test_ok_sends_with_the_field_set_payload_and_marks_sent(self):
        self.order("1", "status", "1 Ready for Build")
        f = Fake()
        code, line = self.go(f, "--apply")
        self.assertEqual((code, line.count("\n")), (0, 0))
        self.assertIn("sent=1 failed=0 pending=0", line)
        self.assertEqual(f.calls, [("project.field.set", {"project": 3, "item_id": "PVTI_1", "field_id": 11, "value": "opt_ready"}, "K:1:status")])
        self.assertEqual(self.rows(), [("K:1:status", "sent", 1)])

    def test_failure_stays_pending_and_the_retry_sends_with_the_same_key(self):
        self.order("1", "release", "v1.2")
        code, _ = self.go(Fake([{"status": "error"}]), "--apply")
        self.assertEqual(code, 2, "an API-error row makes exit 2")
        self.assertEqual(self.rows(), [("K:1:release", "pending", 1)])
        f = Fake()
        _, line = self.go(f, "--apply")
        self.assertIn("sent=1 failed=0 pending=0", line)
        self.assertEqual(f.calls[0][2], "K:1:release")

    def test_a_sent_row_is_not_sent_twice(self):
        self.order("1", "status", "1 Ready for Build")
        self.go(Fake(), "--apply")
        f = Fake()
        self.order("1", "status", "1 Ready for Build")      # same key again: the outbox ignores it
        self.go(f, "--apply")
        self.assertEqual(f.calls, [])
        self.assertEqual(len(self.rows()), 1)

    def test_the_option_id_is_sent_never_the_text(self):
        self.order("1", "release", "1.2")
        f = Fake()
        self.go(f, "--apply")
        self.assertEqual(f.calls[0][1]["value"], "opt_12b")
        self.assertNotIn("1.2", [c[1]["value"] for c in f.calls])

    def test_unmapped_text_is_a_failed_pending_row_with_no_call_and_is_reported(self):
        self.order("1", "status", "3 QA")
        self.order("2", "release", "v9.9")
        f = Fake()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ba.main(["--db", self.db, "--board-json", self.board, "--status-field", "11", "--release-field", "12", "--options", self.opts, "--apply"], client=f, clock=lambda: NOW)
        self.assertEqual(f.calls, [])
        self.assertIn("sent=0 failed=2 pending=2", out.getvalue())
        self.assertIn("no option id for status 3 QA", err.getvalue())
        self.assertIn("no option id for release v9.9", err.getvalue())
        self.assertEqual([r[1] for r in self.rows()], ["pending", "pending"])

    def test_bad_item_ids_make_no_call(self):
        from bifrost import board_writer as bw
        for bad in ("", "abc", None, "{item}", "PVTI_", " 12", True, "1 2"):
            con = db.migrate(db.connect(":memory:"))
            ledger.outbox_put(con, "1", "BOARD_SET", {"field": "status", "value": "0 Backlog"}, "K", 1)
            f = Fake()
            out = bw.send_pending(con, 5, f, {"1": bad}, {"status": 11}, options=OPTS)
            self.assertEqual((f.calls, out["failed"], out["pending"]), ([], 1, 1), repr(bad))
            self.assertTrue(out["errors"][0][1].startswith(("bad item id", "no item id")))
        for ok in ("PVTI_x", "123", 123):
            con = db.migrate(db.connect(":memory:"))
            ledger.outbox_put(con, "1", "BOARD_SET", {"field": "status", "value": "0 Backlog"}, "K", 1)
            f = Fake()
            out = bw.send_pending(con, 5, f, {"1": ok}, {"status": 11}, options=OPTS)
            self.assertEqual((len(f.calls), out["sent"]), (1, 1), repr(ok))

    def test_unexpanded_item_id_on_the_board_file_makes_no_call(self):
        Path(self.board).write_text(json.dumps([{"id": "{item}", "type": "Issue", "content": {"repository": "insyncalan/clark-plan", "number": 1}}]))
        self.order("1", "status", "0 Backlog")
        f = Fake()
        _, line = self.go(f, "--apply")
        self.assertEqual(f.calls, [])
        self.assertIn("failed=1 pending=1", line)

    def test_apply_with_a_missing_or_unreadable_options_file_is_not_checked(self):
        self.order("1", "status", "0 Backlog")
        for content in (None, "not json"):
            if content is None:
                os.remove(self.opts) if os.path.exists(self.opts) else None
            else:
                Path(self.opts).write_text(content)
            f = Fake()
            code, line = self.go(f, "--apply")
            self.assertEqual((code, f.calls), (2, []), line)
            self.assertIn("not_checked", line)
            self.assertEqual(self.rows(), [("K:1:status", "pending", 0)])

    def test_unknown_field_or_value_is_rejected_and_not_checked(self):
        self.order("1", "color", "red")
        self.order("2", "status", "Banana")
        f = Fake()
        code, line = self.go(f, "--apply")
        self.assertEqual(code, 2, line)
        self.assertIn("not_checked=2", line)
        self.assertEqual(f.calls, [])
        self.assertEqual([r[1] for r in self.rows()], ["failed", "failed"])

    def test_dry_run_calls_nothing_and_leaves_the_file_alone(self):
        self.order("1", "status", "1 Ready for Build")
        before = hashlib.md5(Path(self.db).read_bytes()).hexdigest()
        f = Fake()
        code, line = self.go(f)
        self.assertEqual(code, 0)
        self.assertEqual(f.calls, [])
        self.assertIn("pending=1", line)
        self.assertIn("dry-run", line)
        self.assertEqual(hashlib.md5(Path(self.db).read_bytes()).hexdigest(), before)

    def test_a_client_that_raises_is_a_failed_row_not_a_crash(self):
        self.order("1", "status", "1 Ready for Build")
        self.order("2", "status", "1 Ready for Build")
        f = Fake([RuntimeError("boom")])
        code, line = self.go(f, "--apply")
        self.assertEqual(code, 2, "a row that failed (API error) is not a clean run")
        self.assertIn("sent=1 failed=1 pending=1", line)
        self.assertEqual(len(f.calls), 2)

    def test_a_ticket_not_on_the_board_is_failed_and_stays_pending(self):
        self.order("9", "status", "1 Ready for Build")
        f = Fake()
        code, line = self.go(f, "--apply")
        self.assertEqual(code, 2)
        self.assertIn("sent=0 failed=1 pending=1", line)
        self.assertEqual(f.calls, [])

    def test_no_ledger_is_not_checked(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ba.main(["--db", self.db + "x", "--board-json", self.board, "--status-field", "1", "--release-field", "2"], client=Fake(), clock=lambda: NOW)
        self.assertEqual(code, 2)
        self.assertIn("not_checked", out.getvalue())


if __name__ == "__main__":
    unittest.main()
