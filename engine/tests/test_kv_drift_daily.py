"""drift_daily --kv: the drift is the pure kv_drift over rows = {ticket: row dict}; the sqlite cases of test_w9_1_drift mapped to rows. Nothing is opened, nothing is written."""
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
import drift_daily as dd  # noqa: E402

DAY = "2026-11-28"
OK_NOTE = "NOT CHECKED: old_merged not given"


def drift(rows, board, closed=None, old=()):
    return dd.kv_drift(rows, board, DAY, closed if closed is not None else [], list(old) if old is not None else None)


class Pure(unittest.TestCase):
    def test_a_board_that_matches_has_no_difference(self):
        out = drift({"1": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": "1 Ready for Build", "release": None}})
        self.assertEqual((out["board"], out["diffs"], out["not_checked"]), ("checked", [], []))

    def test_kv_7_is_engine_5_merged_and_a_wrong_board_is_a_fix(self):
        out = drift({"1": {"stage": 5, "stage_numbering": 2}}, {"1": {"status": "2 Build", "release": None}}, old=["1"])
        self.assertEqual([(d["kind"], d["ledger"], d["board"]) for d in out["diffs"]], [("fix", "5 Merged", "2 Build")])

    def test_kv_7_without_an_old_merged_entry_is_listed(self):
        out = drift({"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2, "release": "v1"}, "3": {"stage": 5, "stage_numbering": 2}}, {}, old=["3"])
        self.assertEqual(out["merged_unconfirmed"], ["1", "2"])

    def test_old_merged_ticket_below_engine_5_is_merge_missing(self):
        out = drift({"1": {"stage": 2, "stage_numbering": 2}, "2": {"stage": 5, "stage_numbering": 2}}, {}, old=["1", "2", "9"])
        self.assertEqual((out["merge_missing"], out["merged_unconfirmed"]), (["1"], []))

    def test_old_merged_absent_says_not_checked_and_never_guesses(self):
        out = drift({"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 2, "stage_numbering": 2}}, {}, old=None)
        self.assertIn(OK_NOTE, " ".join(out["not_checked"]))
        self.assertEqual((out["merge_missing"], out["merged_unconfirmed"]), ([], []))

    def test_a_wrong_status_a_card_not_on_the_board_and_a_board_only_card(self):
        out = drift({"1": {"stage": 1, "stage_numbering": 2}}, {"X9": {"status": "2 Build", "release": None}})
        self.assertEqual(sorted((d["ticket"], d["kind"]) for d in out["diffs"]), [("1", "fix"), ("X9", "board_only")])

    def test_a_board_that_could_not_be_read_is_not_checked(self):
        out = dd.kv_drift({"1": {"stage": 1, "stage_numbering": 2}}, None, DAY, [], [])
        self.assertEqual((out["board"], out["diffs"]), ("not checked", []))

    def test_rework_reads_as_the_rework_status(self):
        out = drift({"1": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"}}, {"1": {"status": "4 Rework", "release": None}})
        self.assertEqual(out["diffs"], [])

    def test_release_matches_with_a_leading_v_and_a_wrong_one_is_a_release_fix(self):
        ok = drift({"1": {"stage": 6, "stage_numbering": 2, "release": "v1.2"}}, {"1": {"status": "6 Released", "release": "1.2"}})
        self.assertEqual(ok["diffs"], [])
        bad = drift({"1": {"stage": 6, "stage_numbering": 2, "release": "v1.2"}}, {"1": {"status": "6 Released", "release": "v1.3"}})
        self.assertEqual([(d["kind"], d["ledger"], d["board"]) for d in bad["diffs"]], [("release_fix", "1.2", "1.3")])

    def test_release_that_cannot_be_read_is_not_checked(self):
        out = drift({"1": {"stage": 6, "stage_numbering": 2, "release": "  "}}, {"1": {"status": "6 Released", "release": "1.2"}})
        self.assertEqual(out["diffs"], [])
        self.assertTrue(any("ticket 1: no readable release" in x for x in out["not_checked"]))

    def test_bad_board_entries_are_not_checked_and_never_raise(self):
        out = drift({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2}}, {"1": {"status": None}, "2": "text"})
        self.assertEqual(len([x for x in out["not_checked"] if "board entry" in x]), 2)

    def test_stage_out_of_range_and_pair_outside_the_rules_are_not_checked(self):
        out = drift({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}, "3": {"stage": "x", "stage_numbering": 2}, "4": {"stage": 1, "stage_numbering": 2}}, {"4": {"status": "1 Ready for Build", "release": None}})
        self.assertEqual(len([x for x in out["not_checked"] if x.startswith("NOT CHECKED: ticket")]), 3)
        self.assertEqual(out["diffs"], [])

    def test_closed_by_hand_from_the_log_only_for_a_ticket_below_5(self):
        recs = [{"ticket": "1", "actor": "a", "time": "t", "evidence": "u"}, {"ticket": "2", "actor": "a"}]
        out = drift({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 5, "stage_numbering": 2}}, {"1": {"status": "0 Backlog", "release": None}, "2": {"status": "5 Merged", "release": None}}, closed=recs)
        self.assertEqual([(d["ticket"], d["kind"]) for d in out["diffs"]], [("1", "closed_by_hand")])

    def test_without_a_closed_log_closed_by_hand_is_not_checked(self):
        out = dd.kv_drift({"1": {"stage": 1, "stage_numbering": 2}}, {}, DAY, None, [])
        self.assertTrue(any("closed by hand" in x for x in out["not_checked"]))

    def test_the_input_rows_are_not_changed(self):
        rows = {"1": {"stage": 5, "stage_numbering": 2}}
        before = json.dumps(rows)
        drift(rows, {})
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
    def test_failed_key_is_listed(self):
        out = dd.run_kv(Stub({"1": {"stage": 1, "stage_numbering": 2}}, {"2": "ConnectionError"}), {}, DAY, [], [])
        self.assertIn("NOT CHECKED: read of ticket 2 failed: ConnectionError", out["not_checked"])


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.board = os.path.join(self.d.name, "b.json")
        with open(self.board, "w") as f:
            json.dump([], f)

    def run_main(self, args, **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dd.main(args, read_board=lambda now: {}, **kw)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db"])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board])
        self.assertEqual((rc, err.strip()), (2, line))
        op.assert_called_once_with(by="drift-daily")

    def test_kv_is_read_only_apply_and_merged_json_are_refused(self):
        with mock.patch.object(kv_ledger, "open_live", boom):
            for extra in (["--apply"], ["--merged-json", "x"]):
                rc, out, err = self.run_main(["--kv", "--board-json", self.board] + extra)
                self.assertEqual(rc, 2)

    def test_full_run_lists_the_failed_key_old_merged_note_and_exits_2(self):
        stub = Stub({"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 9, "stage_numbering": 2}}, {"3": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board, "--day", DAY])
        self.assertEqual(rc, 2)
        self.assertTrue(stub.closed)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertIn(OK_NOTE, out)
        self.assertIn("ticket 2: KV stage 9", out)

    def test_clean_run_with_old_merged_and_closed_log_exits_0(self):
        om, log = os.path.join(self.d.name, "om.json"), os.path.join(self.d.name, "c.jsonl")
        with open(om, "w") as f:
            json.dump(["1"], f)
        open(log, "w").close()
        bd = os.path.join(self.d.name, "b2.json")
        with open(bd, "w") as f:
            json.dump([{"type": "Issue", "status": "5 Merged", "release": None, "content": {"repository": "insyncalan/clark-plan", "number": 1}}], f)
        stub = Stub({"1": {"stage": 5, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub):
            rc, out, err = self.run_main(["--kv", "--board-json", bd, "--old-merged", om, "--closed-log", log, "--day", DAY])
        self.assertEqual((rc, err), (0, ""), out)

    def test_a_keys_failure_is_one_line_exit_2_and_no_traceback(self):
        line = "NOT CHECKED: read of the ticket keys failed: TimeoutError"

        class KeysFail:
            closed = False
            failed = {}

            def rows(self):
                raise kv_ledger.NotChecked(line)

            def failed_lines(self):
                return []

            def close(self):
                KeysFail.closed = True
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: KeysFail()), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--board-json", self.board, "--day", DAY])
        self.assertEqual(rc, 2)
        self.assertEqual(out.strip().splitlines(), [line])
        self.assertNotIn("Traceback", out + err)
        self.assertTrue(KeysFail.closed)

    def test_a_board_that_could_not_be_read_is_not_checked_exit_2_and_the_kv_is_not_opened(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = dd.main(["--kv", "--day", DAY], read_board=lambda now: None)
        self.assertEqual(rc, 2)
        self.assertIn("not_checked", out.getvalue())
        self.assertIn("the board could not be read", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue() + err.getvalue())

    def test_neither_db_nor_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main([])


if __name__ == "__main__":
    unittest.main()
