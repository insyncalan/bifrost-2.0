"""drift_hourly --kv: the hourly check is the pure kv_hourly over rows = {ticket: row dict}; the sqlite cases of the c11 hourly tests mapped to rows. Nothing is opened, nothing is written."""
import contextlib
import datetime
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import drift_hourly as dh  # noqa: E402

OUTBOX = "NOT CHECKED: BOARD_SET and BOARD_ALERT orders are not in the KV"


def hourly(rows, board):
    return dh.kv_hourly(rows, board)


class Pure(unittest.TestCase):
    def test_a_board_that_matches_has_no_alert(self):
        out = hourly({"1": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": "1 Ready for Build", "release": None}})
        self.assertEqual((out["board"], out["diffs"], out["alerts"]), ("checked", [], []))

    def test_a_status_difference_is_one_alert(self):
        out = hourly({"1": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": "0 Backlog", "release": None}})
        self.assertEqual([(d["kind"], d["ledger"], d["board"]) for d in out["diffs"]], [("fix", "1 Ready for Build", "0 Backlog")])
        self.assertEqual(len(out["alerts"]), 1)
        self.assertIn("ticket 1 Status board '0 Backlog' ledger '1 Ready for Build'", out["alerts"][0]["why"])

    def test_kv_7_is_merged_and_kv_8_is_released(self):
        out = hourly({"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2, "release": "v1.2"}}, {"1": {"status": "5 Merged", "release": None}, "2": {"status": "6 Released", "release": "1.2"}})
        self.assertEqual(out["diffs"], [])

    def test_rework_reads_as_the_rework_status(self):
        out = hourly({"1": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"}}, {"1": {"status": "4 Rework", "release": None}})
        self.assertEqual(out["diffs"], [])

    def test_a_wrong_release_is_an_alert_with_the_release_field(self):
        out = hourly({"1": {"stage": 6, "stage_numbering": 2, "release": "v1.2"}}, {"1": {"status": "6 Released", "release": "v1.3"}})
        self.assertEqual([d["kind"] for d in out["diffs"]], ["release_fix"])
        self.assertIn("Release", out["alerts"][0]["why"])

    def test_board_only_card_and_card_not_on_board(self):
        out = hourly({"1": {"stage": 1, "stage_numbering": 2}}, {"X9": {"status": "2 Build", "release": None}})
        self.assertEqual(sorted((d["ticket"], d["kind"]) for d in out["diffs"]), [("1", "fix"), ("X9", "board_only")])
        self.assertEqual(len(out["alerts"]), 1)      # board_only is listed, not alerted

    def test_a_board_that_could_not_be_read_is_not_checked(self):
        for b in (None, [1]):
            out = hourly({"1": {"stage": 1, "stage_numbering": 2}}, b)
            self.assertEqual((out["board"], out["diffs"], out["alerts"]), ("not checked", [], []))
            self.assertTrue(any("board" in x for x in out["not_checked"]))

    def test_bad_board_entries_are_not_checked_and_never_raise(self):
        out = hourly({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2}, "3": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": None}, "2": "text", "3": {"status": "1 Ready for Build"}})
        self.assertEqual(len([x for x in out["not_checked"] if "board entry" in x]), 3)
        self.assertEqual(out["alerts"], [])

    def test_release_that_cannot_be_read_is_not_checked(self):
        out = hourly({"1": {"stage": 6, "stage_numbering": 2, "release": "  "}}, {"1": {"status": "6 Released", "release": "1.2"}})
        self.assertEqual(out["diffs"], [])
        self.assertTrue(any("ticket 1: no readable release" in x for x in out["not_checked"]))

    def test_stage_out_of_range_and_pair_outside_the_rules_are_not_checked(self):
        out = hourly({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}, "3": {"stage": "x", "stage_numbering": 2}, "4": {"stage": 1, "stage_numbering": 2}}, {"4": {"status": "1 Ready for Build", "release": None}})
        self.assertEqual(len([x for x in out["not_checked"] if x.startswith("NOT CHECKED: ticket")]), 3)
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_the_outbox_checks_are_always_said_not_checked_never_guessed(self):
        out = hourly({"1": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": "1 Ready for Build", "release": None}})
        self.assertIn(OUTBOX, out["not_checked"])
        self.assertEqual(out["stale"], "not checked")

    def test_the_input_rows_are_not_changed(self):
        rows = {"1": {"stage": 5, "stage_numbering": 2}}
        before = json.dumps(rows)
        hourly(rows, {})
        self.assertEqual(json.dumps(rows), before)


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed = rows, failed or {}
        self.closed = False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


def boom(*a, **k):
    raise AssertionError("opened")


class RunKv(unittest.TestCase):
    def test_failed_key_is_listed_and_counted(self):
        out = dh.run_kv(Stub({"1": {"stage": 1, "stage_numbering": 2}}, {"2": "ConnectionError"}), {})
        self.assertIn("NOT CHECKED: read of ticket 2 failed: ConnectionError", out["not_checked"])
        self.assertEqual(out["read_failed"], 1)


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.board = os.path.join(self.d.name, "b.json")

    def write_board(self, status="1 Ready for Build"):
        with open(self.board, "w") as f:
            json.dump([{"type": "Issue", "status": status, "release": None, "content": {"repository": "insyncalan/clark-plan", "number": 1}}], f)

    def run_main(self, args, **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dh.main(args, clock=lambda: 100, **kw)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db"])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        self.write_board()
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual((rc, err.strip()), (2, line))
        op.assert_called_once_with(by="drift-hourly")

    def test_a_board_that_cannot_be_read_exits_2_before_the_kv_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom):
            rc, out, err = self.run_main(["--kv"], read_board=lambda t: None)
        self.assertEqual(rc, 2)
        self.assertIn("the board could not be read", out)

    def test_neither_db_nor_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main([])

    def test_a_difference_is_exit_1_with_its_alert_line_and_the_kv_is_closed(self):
        self.write_board("0 Backlog")
        stub = Stub({"1": {"stage": 1, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 1)
        self.assertTrue(stub.closed)
        self.assertTrue(out.splitlines()[0].startswith("drift_hourly 1970-01-01"))
        self.assertIn(" kv board=checked diffs=1 stale=not_checked alerts=1 ", out.splitlines()[0])
        self.assertIn("ALERT to=Wanda board differs from ledger: ticket 1 Status", out)

    def test_a_clean_board_is_exit_2_because_the_outbox_is_not_checked(self):
        self.write_board()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub({"1": {"stage": 1, "stage_numbering": 2}})):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 2)
        self.assertIn(OUTBOX, out)
        self.assertNotIn("ALERT to=", out)

    def test_a_failed_key_and_an_out_of_range_stage_are_exit_2_even_with_an_alert(self):
        self.write_board("0 Backlog")
        stub = Stub({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertIn("ticket 2: KV stage 9", out)
        self.assertIn("ALERT", out)

    def test_without_kv_the_sqlite_path_is_unchanged(self):
        rc, out, err = self.run_main(["--db", os.path.join(self.d.name, "none.db")])
        self.assertEqual((rc, out), (2, "drift_hourly %s not_checked (the ledger file is not there)\n" % datetime.datetime.fromtimestamp(100, dh.DUBAI).strftime("%Y-%m-%d %H:%M")))


if __name__ == "__main__":
    unittest.main()
