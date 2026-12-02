"""board_apply --kv: the plan (which board Status cards would change) is the pure kv_plan over rows = {ticket: KV row dict} and the board read from a caller-supplied file. Nothing is opened, nothing is sent, nothing is written."""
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
import board_apply as ba  # noqa: E402

NOW = datetime.datetime(2026, 11, 28, 12, 0, tzinfo=ba.DUBAI)
REPO = "insyncalan/clark-plan"


def item(n, status, iid=None):
    return {"id": iid or "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": REPO, "number": n}}


def board(*pairs):
    return {str(n): {"status": s, "release": None} for n, s in pairs}


def ids(*ns):
    return {str(n): "PVTI_%d" % n for n in ns}


class Pure(unittest.TestCase):
    def test_a_board_that_matches_has_nothing_to_set(self):
        out = ba.kv_plan({"1": {"stage": 1, "stage_numbering": 2}}, board((1, "1 Ready for Build")), ids(1))
        self.assertEqual((out["orders"], out["same"], out["not_checked"]), ([], 1, []))

    def test_a_wrong_status_is_one_order_with_the_item_id(self):
        out = ba.kv_plan({"1": {"stage": 1, "stage_numbering": 2}}, board((1, "0 Backlog")), ids(1))
        self.assertEqual(out["orders"], [{"ticket": "1", "field": "status", "frm": "0 Backlog", "to": "1 Ready for Build", "item": "PVTI_1"}])

    def test_kv_7_is_merged_and_kv_8_is_released(self):
        out = ba.kv_plan({"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2}}, board((1, "2 Build"), (2, "5 Merged")), ids(1, 2))
        self.assertEqual([(o["ticket"], o["to"]) for o in out["orders"]], [("1", "5 Merged"), ("2", "6 Released")])

    def test_sub_state_refines_kv_3_to_6(self):
        rows = {"1": {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}, "2": {"stage": 4, "stage_numbering": 2}, "3": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"}, "4": {"stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge"}}
        out = ba.kv_plan(rows, board((1, "x"), (2, "x"), (3, "x"), (4, "x")), ids(1, 2, 3, 4))
        self.assertEqual([(o["ticket"], o["to"]) for o in out["orders"]], [("1", "3 QA"), ("2", "4 Ready to Merge"), ("3", "4 Rework"), ("4", "4 Ready to Merge")])

    def test_a_stage_3_to_6_row_without_sub_state_is_read_by_its_number(self):
        out = ba.kv_plan({"1": {"stage": 3, "stage_numbering": 2}}, board((1, "0 Backlog")), ids(1))
        self.assertEqual(out["orders"][0]["to"], "3 QA")

    def test_a_card_not_on_the_board_is_not_checked_and_has_no_order(self):
        out = ba.kv_plan({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2}}, board((1, "0 Backlog")), ids(1))
        self.assertEqual(out["not_on_board"], ["2"])
        self.assertEqual([o["ticket"] for o in out["orders"]], ["1"])
        self.assertTrue(any("ticket 2" in x and "not on the board" in x for x in out["not_checked"]))

    def test_a_card_on_the_board_without_an_item_id_is_not_checked(self):
        out = ba.kv_plan({"1": {"stage": 1, "stage_numbering": 2}}, board((1, "0 Backlog")), {})
        self.assertEqual(out["orders"], [])
        self.assertTrue(any("ticket 1" in x and "item id" in x for x in out["not_checked"]))

    def test_board_only_cards_get_no_order(self):
        out = ba.kv_plan({"1": {"stage": 1, "stage_numbering": 2}}, board((1, "1 Ready for Build"), (9, "2 Build")), ids(1, 9))
        self.assertEqual((out["orders"], out["same"], out["not_checked"]), ([], 1, []))

    def test_a_board_entry_without_status_text_is_not_checked_and_never_raises(self):
        out = ba.kv_plan({"1": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": None, "release": None}}, ids(1))
        self.assertEqual(out["orders"], [])
        self.assertTrue(any("ticket 1" in x and "status" in x for x in out["not_checked"]))

    def test_stage_out_of_range_and_pair_outside_the_rules_are_not_checked(self):
        rows = {"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}, "3": {"stage": True, "stage_numbering": 2}}
        out = ba.kv_plan(rows, board((1, "x"), (2, "x"), (3, "x")), ids(1, 2, 3))
        self.assertEqual(out["orders"], [])
        self.assertEqual(len(out["not_checked"]), 3)
        self.assertIn("ticket 1: KV stage 9", out["not_checked"][0])

    def test_release_is_not_planned_and_said_so(self):
        out = ba.kv_plan({"1": {"stage": 6, "stage_numbering": 2, "release": "v1"}}, board((1, "6 Released")), ids(1))
        self.assertEqual(out["orders"], [])
        self.assertIn("release", ba.KV_RELEASE_NOTE)

    def test_the_input_rows_are_not_changed(self):
        rows = {"1": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"}}
        before = json.dumps(rows, sort_keys=True)
        ba.kv_plan(rows, board((1, "x")), ids(1))
        self.assertEqual(json.dumps(rows, sort_keys=True), before)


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
    def test_failed_key_is_listed_first(self):
        out = ba.run_kv(Stub({"1": {"stage": 1, "stage_numbering": 2}}, {"2": "ConnectionError"}), board((1, "1 Ready for Build")), ids(1))
        self.assertEqual(out["not_checked"][0], "NOT CHECKED: read of ticket 2 failed: ConnectionError")


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.board = os.path.join(self.d.name, "b.json")
        self.put(self.board, [item(1, "0 Backlog")])

    def put(self, path, data):
        with open(path, "w") as f:
            json.dump(data, f)

    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ba.main(args, clock=lambda: NOW)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db", "--board-json", self.board])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual((rc, err.strip()), (2, line))
        op.assert_called_once_with(by="board-apply")

    def test_apply_with_kv_is_not_built_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--apply", "--board-json", self.board])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: --apply is not built for --kv", out + err)

    def test_the_board_file_is_required_and_a_missing_one_is_not_checked_before_opening(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv"])
            rc2, out2, err2 = self.run_main(["--kv", "--board-json", os.path.join(self.d.name, "none.json")])
        self.assertEqual((rc, rc2), (2, 2))
        self.assertIn("NOT CHECKED", out + err)
        self.assertIn("NOT CHECKED", out2 + err2)

    def test_field_ids_and_options_are_not_needed_for_the_plan(self):
        stub = Stub({"1": {"stage": 1, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 0, out + err)

    def test_dry_plan_prints_the_order_and_the_counts_and_closes(self):
        stub = Stub({"1": {"stage": 1, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 0)
        self.assertTrue(stub.closed)
        self.assertIn("board_apply 2026-11-28 kv would_set=1 same=0 not_on_board=0 not_checked=0 dry-run", out)
        self.assertIn("would set ticket 1 status '0 Backlog' -> '1 Ready for Build' (item PVTI_1)", out)

    def test_failed_key_and_out_of_range_row_exit_2_and_are_listed(self):
        stub = Stub({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertIn("ticket 2: KV stage 9", out)

    def test_matching_board_exits_0(self):
        self.put(self.board, [item(1, "1 Ready for Build")])
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Stub({"1": {"stage": 1, "stage_numbering": 2}})):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual(rc, 0, out)

    def test_neither_db_nor_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main(["--board-json", self.board])


if __name__ == "__main__":
    unittest.main()
