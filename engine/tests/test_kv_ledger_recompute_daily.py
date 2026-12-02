"""ledger_recompute_daily --kv: the KV holds no event log, so the recompute is NOT CHECKED; the one check on rows is the (stage, sub_state) pair against the rules. Nothing is opened but the KV, nothing is written."""
import contextlib
import io
import os
import sqlite3
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import ledger_recompute_daily as rd  # noqa: E402

DAY = "2026-11-28"
NO_LOG = "NOT CHECKED: the KV holds no event log to recompute from"


class Pure(unittest.TestCase):
    def test_rows_inside_the_rules_have_no_outside_pair(self):
        rows = {"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 3, "sub_state": "qa", "stage_numbering": 2}, "3": {"stage": 5, "stage_numbering": 2}, "4": {"stage": 4, "stage_numbering": 2}, "5": {"stage": 4, "sub_state": "rework", "stage_numbering": 2}}
        out = rd.kv_check(rows)
        self.assertEqual((out["tickets"], out["outside"], out["provisional"]), (5, [], ["4"]))

    def test_pairs_and_stages_outside_the_rules_are_listed_in_ticket_order(self):
        rows = {"10": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "sub_state": "qa", "stage_numbering": 2}, "3": {"stage": "x", "stage_numbering": 2}, "4": {"stage": 1, "stage_numbering": 2}, "5": {"stage": 3, "sub_state": "bogus", "stage_numbering": 2}}
        out = rd.kv_check(rows)
        self.assertEqual(out["tickets"], 5)
        self.assertEqual([x.split(":")[1].split()[1] for x in out["outside"]], ["2", "3", "5", "10"])
        self.assertTrue(all(x.startswith("NOT CHECKED: ticket") for x in out["outside"]))

    def test_provisional_rows_are_counted_not_failed(self):
        out = rd.kv_check({"1": {"stage": 3, "stage_numbering": 2}, "2": {"stage": 4, "stage_numbering": 2}, "3": {"stage": 3, "sub_state": "qa", "stage_numbering": 2}})
        self.assertEqual((out["outside"], out["provisional"]), ([], ["1", "2"]))

    def test_a_non_dict_row_is_no_row_and_the_input_is_not_changed(self):
        rows = {"1": None, "2": {"stage": 2, "stage_numbering": 2}}
        out = rd.kv_check(rows)
        self.assertEqual((out["tickets"], out["outside"]), (1, []))
        self.assertEqual(rows, {"1": None, "2": {"stage": 2, "stage_numbering": 2}})

    def test_the_lines_say_not_checked_with_the_reason_and_never_ok(self):
        lines = rd.kv_lines(DAY, rd.kv_check({"1": {"stage": 1, "stage_numbering": 2}}), [])
        self.assertTrue(lines[0].startswith("recompute %s kv tickets=1 " % DAY))
        self.assertIn(NO_LOG, lines[0])
        self.assertNotIn(" ok", lines[0])
        self.assertIn("event_log", lines[0])


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed, self.closed, self.reads = rows, failed or {}, False, 0

    def rows(self):
        self.reads += 1
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


class RunKv(unittest.TestCase):
    def test_rows_are_read_once_and_a_failed_key_is_listed(self):
        s = Stub({"1": {"stage": 1, "stage_numbering": 2}}, {"2": "ConnectionError"})
        out = rd.run_kv(s)
        self.assertEqual(s.reads, 1)
        self.assertEqual(out["failed"], ["NOT CHECKED: read of ticket 2 failed: ConnectionError"])


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def run_main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rd.main(args)
        return rc, out.getvalue(), err.getvalue()

    def test_kv_with_db_is_refused_and_nothing_is_opened(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--db", "x.db"])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

    def test_not_checked_from_open_live_is_one_line_exit_2_no_db_fallback(self):
        line = "NOT CHECKED: live KV not reachable: test"
        op = mock.Mock(side_effect=kv_ledger.NotChecked(line))
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv"])
        self.assertEqual((rc, out, err.strip()), (2, "", line))
        op.assert_called_once_with(by="ledger-recompute-daily")

    def test_clean_rows_still_exit_2_because_the_recompute_is_not_checked(self):
        s = Stub({"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 5, "stage_numbering": 2}})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: s), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--day", DAY])
        self.assertEqual((rc, err), (2, ""))
        self.assertTrue(s.closed)
        self.assertIn(NO_LOG, out)
        self.assertIn("tickets=2", out)
        self.assertIn("outside=0", out)

    def test_full_run_lists_failed_key_and_outside_rows(self):
        s = Stub({"1": {"stage": 9, "stage_numbering": 2}, "2": {"stage": 1, "sub_state": "qa", "stage_numbering": 2}, "3": {"stage": 2, "stage_numbering": 2}}, {"4": "X"})
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: s):
            rc, out, err = self.run_main(["--kv", "--day", DAY])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: read of ticket 4 failed: X", out)
        self.assertIn("ticket 1: KV stage 9", out)
        self.assertIn("ticket 2: KV stage 1 with sub_state 'qa'", out)
        self.assertIn("outside=2", out)

    def test_neither_db_nor_kv_is_a_usage_error(self):
        with self.assertRaises(SystemExit):
            self.run_main([])


if __name__ == "__main__":
    unittest.main()
