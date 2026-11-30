"""back_move --kv: run_kv moves one ticket on a KVLedger (FakeKV) through KVLedger.move only."""
import contextlib
import io
import unittest
from unittest import mock

from bifrost import back_move as bm
from bifrost import kv_ledger
import kvfix


class KvBackMove(unittest.TestCase):
    def setUp(self):
        self.k, self.log = kvfix.make({"1": {"row": 1, "stage": 7, "title": "t"}, "2": {"row": 2, "stage": 3}}, by="back-move")

    def test_dry_describes_the_move_and_writes_nothing(self):
        code, lines = bm.run_kv(self.k, "1", "2")
        self.assertEqual(code, 0)
        self.assertIn("1", lines[0])
        self.assertIn("KV stage 7 -> 2", lines[0])
        self.assertEqual(self.k.kv_stage("1"), 7)
        self.assertEqual(kvfix.log_lines(self.log), [])

    def test_apply_moves_and_writes_one_log_line(self):
        code, lines = bm.run_kv(self.k, "1", "1", apply=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.k.kv_stage("1"), 1)
        self.assertEqual(self.k.get("1")[0]["title"], "t")
        self.assertEqual(len(kvfix.log_lines(self.log)), 1)

    def test_a_forward_move_needs_done_check_and_then_goes_through(self):
        code, lines = bm.run_kv(self.k, "2", "5", apply=True)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", lines[0])
        self.assertEqual(self.k.kv_stage("2"), 3)
        code, _ = bm.run_kv(self.k, "2", "5", apply=True, done_check="c1")
        self.assertEqual((code, self.k.kv_stage("2")), (0, 7))
        self.assertIn("c1", kvfix.log_lines(self.log)[0])

    def test_engine_3_4_4R_are_not_checked_and_write_nothing(self):      # name kept; ruling R1: only 4R from a row outside KV 3..6 is NOT CHECKED now
        code, lines = bm.run_kv(self.k, "1", "4R", apply=True, done_check="c")
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", lines[0])
        self.assertEqual(self.k.kv_stage("1"), 7)
        self.assertEqual(kvfix.log_lines(self.log), [])

    def test_engine_3_4_4R_move_with_a_sub_state(self):
        code, _ = bm.run_kv(self.k, "1", "3", apply=True)
        self.assertEqual((code, self.k.kv_stage("1"), self.k.sub_state("1")), (0, 3, "qa"))
        code, _ = bm.run_kv(self.k, "1", "4R", apply=True, done_check="c")
        self.assertEqual((code, self.k.kv_stage("1"), self.k.sub_state("1")), (0, 3, "rework"))
        code, _ = bm.run_kv(self.k, "1", "4", apply=True, done_check="c")
        self.assertEqual((code, self.k.kv_stage("1"), self.k.sub_state("1")), (0, 6, "ready_to_merge"))
        self.assertEqual(len(kvfix.log_lines(self.log)), 3)

    def test_a_missing_row_is_not_checked_and_writes_nothing(self):
        code, lines = bm.run_kv(self.k, "99", "1", apply=True)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", lines[0])
        self.assertIn("no row", lines[0])
        self.assertEqual(kvfix.log_lines(self.log), [])

    def test_already_there_writes_nothing(self):
        code, lines = bm.run_kv(self.k, "1", "5", apply=True, done_check="c")
        self.assertEqual((code, kvfix.log_lines(self.log)), (0, []))
        self.assertIn("nothing to do", lines[0])

    def test_a_refusal_of_the_guard_is_not_bypassed(self):
        k, log = kvfix.make({"1": {"row": 1, "stage": 7}}, by="")
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", lines[0])
        self.assertEqual(k.kv_stage("1"), 7)

    def test_the_cli_with_kv_says_not_reachable_and_exits_2(self):
        seen = []

        def boom(by, wo_dir=None):
            seen.append(by)
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
            code = bm.main(["--kv", "--ticket", "1", "--to", "1", "--ts", "5"])
        self.assertEqual(code, 2)
        self.assertEqual(seen, ["back-move"])
        self.assertEqual(err.getvalue().strip(), "NOT CHECKED: live KV not reachable: x")


class SqliteUnchanged(unittest.TestCase):
    def test_without_kv_the_db_is_still_required(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as c:
            bm.main(["--ticket", "1", "--to", "1", "--ts", "5"])
        self.assertEqual(c.exception.code, 2)

    def test_without_kv_a_missing_db_is_not_checked(self):
        self.assertEqual(bm.run("/nonexistent.db", 5, "1", "1")[0], 2)


if __name__ == "__main__":
    unittest.main()
