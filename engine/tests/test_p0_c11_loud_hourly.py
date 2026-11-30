"""P0 C11 gaps: (a) an unknown Status for a stage is LOUD (an alert order, never a silent False) and a new ticket's first move queues its Status order; (b) the hourly board=ledger check alerts on a difference or a BOARD_SET pending over an hour. Fakes only."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import drift_hourly as dh  # noqa: E402
from bifrost import db, drift, ledger  # noqa: E402
from bifrost.board_queue import queue_move  # noqa: E402
from tests.p0_helpers import mem, move, orders  # noqa: E402


class UnknownStatusIsLoud(unittest.TestCase):
    def test_an_unknown_stage_puts_an_alert_record_not_a_silent_false(self):
        con = mem()
        self.assertEqual(queue_move(con, "T9", 3, "2 Build", 99, None, 500), "alert")
        al = orders(con, "BOARD_ALERT")
        self.assertEqual(len(al), 1)
        self.assertEqual(al[0][0], "T9")
        self.assertIn("99", al[0][1]["why"])
        self.assertEqual(al[0][2], "BOARD_ALERT:T9:status:seq3")
        self.assertEqual(orders(con), [])      # no BOARD_SET for a text we do not have

    def test_the_same_unknown_move_twice_is_one_alert(self):
        con = mem()
        queue_move(con, "T9", 3, None, 99, None, 500)
        queue_move(con, "T9", 3, None, 99, None, 501)
        self.assertEqual(len(orders(con, "BOARD_ALERT")), 1)

    def test_a_missing_stage_is_loud_too(self):
        con = mem()
        self.assertEqual(queue_move(con, "T9", 1, None, None, None, 500), "alert")

    def test_a_known_unchanged_status_is_still_false_and_quiet(self):
        con = mem()
        self.assertIs(queue_move(con, "T1", 2, "1 Ready for Build", 1, None, 500), False)
        self.assertEqual(orders(con, "BOARD_ALERT"), [])

    def test_the_first_move_of_a_new_ticket_queues_its_status_order_in_the_same_transaction(self):
        con = mem()
        move(con, "T1", 0)
        self.assertEqual([(t, o) for t, o, _ in orders(con)], [("T1", {"field": "status", "value": "0 Backlog"})])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], 1)

    def test_the_first_move_queues_even_when_prev_text_is_none_for_a_known_stage(self):
        con = mem()
        self.assertIs(queue_move(con, "T2", 1, None, 0, None, 500), True)


def board_of(**kw):
    return {t: {"status": s, "release": None} for t, s in kw.items()}


class Hourly(unittest.TestCase):
    def ledger_with(self, upto=2):
        con = mem()
        for n in range(upto):
            move(con, "T1", n)
        return con

    def test_board_equal_to_ledger_is_quiet(self):
        con = self.ledger_with()
        out = drift.run_hourly(con, board_of(T1="1 Ready for Build"), 2000)
        self.assertEqual((out["board"], out["diffs"], out["stale"], out["alerts"]), ("checked", [], [], []))

    def test_a_board_that_differs_is_a_loud_alert(self):
        con = self.ledger_with()
        out = drift.run_hourly(con, board_of(T1="0 Backlog"), 2000)
        self.assertEqual([d["kind"] for d in out["diffs"]], ["fix"])
        self.assertEqual(len(out["alerts"]), 1)
        self.assertEqual(out["alerts"][0]["to"], drift.ALERT_TO)
        self.assertIn("T1", out["alerts"][0]["why"])

    def test_it_writes_nothing(self):
        con = self.ledger_with()
        before = con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        drift.run_hourly(con, board_of(T1="0 Backlog"), 2000)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], before)

    def test_a_pending_board_set_over_an_hour_is_an_alert_and_under_an_hour_is_not(self):
        con = self.ledger_with()      # orders created at ts=1 (submit default now)
        ok = board_of(T1="1 Ready for Build")
        self.assertEqual(drift.run_hourly(con, ok, 1 + 3600)["alerts"], [])
        out = drift.run_hourly(con, ok, 1 + 3601)
        self.assertEqual(len(out["stale"]), 2)
        self.assertEqual(len(out["alerts"]), 1)
        self.assertIn("older than an hour", out["alerts"][0]["why"])

    def test_a_sent_board_set_is_not_stale(self):
        con = self.ledger_with()
        con.execute("UPDATE outbox SET status = 'sent'")
        self.assertEqual(drift.run_hourly(con, board_of(T1="1 Ready for Build"), 99999)["alerts"], [])

    def test_a_pending_board_alert_is_told(self):
        con = self.ledger_with()
        queue_move(con, "T1", 5, None, 99, None, 10)
        out = drift.run_hourly(con, board_of(T1="1 Ready for Build"), 20)
        self.assertEqual(len(out["alerts"]), 1)
        self.assertIn("unknown", out["alerts"][0]["why"])

    def test_a_board_that_could_not_be_read_is_not_checked_never_a_pass(self):
        out = drift.run_hourly(self.ledger_with(), None, 2000)
        self.assertEqual(out["board"], "not checked")
        self.assertEqual(out["alerts"], [])
        self.assertTrue(out["not_checked"])


class HourlyTool(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db, self.board = os.path.join(d.name, "l.db"), os.path.join(d.name, "b.json")
        con = db.migrate(db.connect(self.db))
        for n in range(2):
            move(con, "1", n)
        con.close()

    def go(self, status, now=100):
        Path(self.board).write_text(json.dumps([{"type": "Issue", "status": status, "release": None, "content": {"repository": "insyncalan/clark-plan", "number": 1}}]))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dh.main(["--db", self.db, "--board-json", self.board], clock=lambda: now)
        return code, out.getvalue()

    def test_clean_exit_0(self):
        code, text = self.go("1 Ready for Build")
        self.assertEqual(code, 0)
        self.assertNotIn("ALERT", text)

    def test_a_difference_prints_ALERT_and_exits_1(self):
        code, text = self.go("0 Backlog")
        self.assertEqual(code, 1)
        self.assertIn("ALERT", text)

    def test_no_ledger_is_not_checked_exit_2(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dh.main(["--db", self.db + ".none", "--board-json", self.board], clock=lambda: 100)
        self.assertEqual(code, 2)
        self.assertIn("not_checked", out.getvalue())

    def test_the_ledger_file_is_not_touched(self):
        before = Path(self.db).read_bytes()
        self.go("0 Backlog")
        self.assertEqual(Path(self.db).read_bytes(), before)

    def test_the_daily_job_still_imports_and_runs(self):
        import drift_daily
        self.assertTrue(callable(drift_daily.main))


if __name__ == "__main__":
    unittest.main()
