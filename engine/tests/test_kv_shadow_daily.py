"""shadow_daily --kv: the engine side is built from KV rows = {ticket: row dict} by pure functions; the sqlite cases of test_w9_2c_shadow_daily mapped to rows. Nothing is opened, nothing is written. The KV holds no event log: events are NOT CHECKED, so a KV day is never clean."""
import contextlib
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
import shadow_daily as sd  # noqa: E402

DAY = "2026-11-28"
EV = "NOT CHECKED: events"
PLAN = "insyncalan/clark-plan"


def keeper(tickets, writes=None, events=None):
    return {"tickets": tickets, "events": events, "writes": writes if writes is not None else []}


def kt(stage, release=None):
    return {"stage": stage, "release": release}


def day(rows, board, kp, explained=None):
    return sd.kv_day(DAY, rows, board, kp, explained)


class Pure(unittest.TestCase):
    def test_a_matching_day_has_no_diff_but_is_never_clean_events_are_not_checked(self):
        out = day({"7": {"stage": 0, "stage_numbering": 2}}, {"7": {"status": "0 Backlog", "release": None}}, keeper({"7": kt("0 Backlog")}))
        self.assertEqual((out["status"], out["diffs"]), ("not_checked", []))
        self.assertTrue(any(x.startswith(EV) for x in out["not_checked"]))

    def test_a_stage_difference_is_unexplained_and_a_reason_explains_it(self):
        rows, board, kp = {"7": {"stage": 0, "stage_numbering": 2}}, {"7": {"status": "0 Backlog", "release": None}}, keeper({"7": kt("2 Build")})
        out = day(rows, board, kp)
        self.assertEqual(out["status"], "unexplained")
        self.assertEqual([(d["kind"], d["key"], d["engine"], d["keeper"], d["explained"]) for d in out["diffs"]], [("stage", "7", "0 Backlog", "2 Build", None)])
        out = day(rows, board, kp, {("stage", "7"): "ruled"})
        self.assertEqual((out["status"], out["diffs"][0]["explained"]), ("not_checked", "ruled"))

    def test_kv_stages_by_name_7_is_merged_8_is_released_sub_state_refines(self):
        rows = {"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2, "release": "v1.2"}, "3": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"}, "4": {"stage": 4, "stage_numbering": 2}, "5": {"stage": 3, "stage_numbering": 2}}
        side = sd.kv_engine_side(rows, {})
        self.assertEqual({t: v["stage"] for t, v in side["tickets"].items()}, {"1": "5 Merged", "2": "6 Released", "3": "4 Rework", "4": "4 Ready to Merge", "5": "3 QA"})
        self.assertEqual(side["tickets"]["2"]["release"], "1.2")
        self.assertEqual(side["tickets"]["1"]["release"], None)

    def test_release_is_compared_with_a_leading_v_dropped_and_a_wrong_one_is_a_diff(self):
        rows = {"1": {"stage": 6, "stage_numbering": 2, "release": "v1.2"}}
        board = {"1": {"status": "6 Released", "release": "1.2"}}
        self.assertEqual(day(rows, board, keeper({"1": kt("6 Released", "1.2")}))["diffs"], [])
        out = day(rows, board, keeper({"1": kt("6 Released", "v1.3")}))
        self.assertEqual([(d["kind"], d["engine"], d["keeper"]) for d in out["diffs"]], [("release", "1.2", "1.3")])

    def test_a_released_row_without_a_readable_release_is_not_checked_and_left_out_of_both_sides(self):
        out = day({"1": {"stage": 6, "stage_numbering": 2, "release": "  "}, "2": {"stage": 1, "stage_numbering": 2}}, {"2": {"status": "1 Ready for Build", "release": None}}, keeper({"1": kt("6 Released", "1.2"), "2": kt("1 Ready for Build")}))
        self.assertEqual(out["diffs"], [])
        self.assertTrue(any("ticket 1: no readable release" in x for x in out["not_checked"]))

    def test_stage_out_of_range_and_pair_outside_the_rules_are_not_checked_and_left_out(self):
        rows = {"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}, "3": {"stage": "x", "stage_numbering": 2}, "4": {"stage": 1, "stage_numbering": 2}}
        out = day(rows, {"4": {"status": "1 Ready for Build", "release": None}}, keeper({"4": kt("1 Ready for Build"), "1": kt("0 Backlog")}))
        self.assertEqual(len([x for x in out["not_checked"] if x.startswith("NOT CHECKED: ticket")]), 3)
        self.assertEqual(out["diffs"], [])

    def test_would_be_board_writes_are_the_fixes_against_the_board_and_a_keeper_write_is_compared(self):
        rows = {"1": {"stage": 1, "stage_numbering": 2}}
        board = {"1": {"status": "2 Build", "release": None}}
        out = day(rows, board, keeper({"1": kt("1 Ready for Build")}))
        self.assertEqual([(d["kind"], d["key"], d["engine"], d["keeper"]) for d in out["diffs"]], [("write", "1/status/1 Ready for Build", True, False)])
        out = day(rows, board, keeper({"1": kt("1 Ready for Build")}, [{"ticket": "1", "field": "status", "value": None}]))
        self.assertEqual(out["diffs"], [])

    def test_a_missing_or_unreadable_side_is_not_checked_with_the_reason(self):
        out = sd.kv_day(DAY, {"1": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": "1 Ready for Build", "release": None}}, None)
        self.assertEqual((out["status"], out["diffs"]), ("not_checked", []))
        self.assertTrue(any("keeper side" in x for x in out["not_checked"]))
        out = sd.kv_day(DAY, {"1": {"stage": 1, "stage_numbering": 2}}, None, keeper({}))
        self.assertTrue(any("board" in x for x in out["not_checked"]))
        out = sd.kv_day(DAY, {"1": {"stage": 1, "stage_numbering": 2}}, {}, keeper({"1": kt("1 Ready for Build")}, writes=None) | {"writes": None})
        self.assertEqual(out["status"], "not_checked")

    def test_keeper_events_are_ignored_not_compared(self):
        out = day({"7": {"stage": 0, "stage_numbering": 2}}, {"7": {"status": "0 Backlog", "release": None}}, keeper({"7": kt("0 Backlog")}, events=["github:a", "github:b"]))
        self.assertEqual(out["diffs"], [])

    def test_the_input_rows_are_not_changed(self):
        rows = {"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2, "release": "v1"}}
        before = json.dumps(rows)
        day(rows, {}, keeper({}))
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


class RunKv(unittest.TestCase):
    def test_failed_key_is_listed_and_rows_are_read_once(self):
        stub = Stub({"1": {"stage": 1, "stage_numbering": 2}}, {"2": "ConnectionError"})
        stub.rows = mock.Mock(return_value=stub._rows)
        out = sd.run_kv(stub, DAY, {}, keeper({}), None)
        self.assertIn("NOT CHECKED: read of ticket 2 failed: ConnectionError", out["not_checked"])
        stub.rows.assert_called_once_with()


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        t = self.d.name
        self.state = os.path.join(t, "state")
        self.board, self.keeper = os.path.join(t, "b.json"), os.path.join(t, "k.json")
        self.put(self.board, [{"status": "0 Backlog", "release": None, "type": "Issue", "content": {"number": 7, "repository": PLAN}}])
        self.put(self.keeper, keeper({"7": kt("0 Backlog")}))

    @staticmethod
    def put(path, obj):
        with open(path, "w") as f:
            json.dump(obj, f)

    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = sd.main(args)
        return rc, out.getvalue(), err.getvalue()

    def kv_args(self, *extra):
        return ["--kv", "--day", DAY, "--board-json", self.board, "--keeper-json", self.keeper, "--state-dir", self.state] + list(extra)

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db"])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(self.kv_args())
        self.assertEqual((rc, err.strip()), (2, line))
        op.assert_called_once_with(by="shadow-daily")

    def test_full_run_lists_failed_key_events_note_writes_no_day_file_and_exits_2(self):
        stub = Stub({"7": {"stage": 0, "stage_numbering": 2}, "8": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(self.kv_args())
        self.assertEqual(rc, 2, out)
        self.assertTrue(stub.closed)
        self.assertIn("NOT_CHECKED", out.splitlines()[0])
        self.assertIn(" kv ", out.splitlines()[0])
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertIn("ticket 8: KV stage 9", out)
        self.assertIn(EV, out)
        self.assertFalse(os.path.exists(self.state))      # --kv writes no day file

    def test_an_unexplained_difference_is_in_the_line(self):
        self.put(self.keeper, keeper({"7": kt("2 Build")}))
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub({"7": {"stage": 0, "stage_numbering": 2}})):
            rc, out, err = self.run_main(self.kv_args())
        self.assertEqual(rc, 2)
        self.assertIn("UNEXPLAINED diffs=1 unexplained=1", out.splitlines()[0])

    def test_no_board_and_no_keeper_file_are_not_checked_with_the_reason(self):
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub({"7": {"stage": 0, "stage_numbering": 2}})):
            rc, out, err = self.run_main(["--kv", "--day", DAY, "--keeper-json", os.path.join(self.d.name, "none.json"), "--board-json", os.path.join(self.d.name, "none2.json"), "--state-dir", self.state])
        self.assertEqual(rc, 2)
        self.assertIn("not_read=board,keeper side", out)

    def test_neither_db_nor_kv_still_runs_the_sqlite_path_and_not_checked_without_a_ledger(self):
        rc, out, err = self.run_main(["--day", DAY, "--board-json", self.board, "--state-dir", self.state])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
