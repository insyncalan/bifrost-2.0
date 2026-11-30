"""cutover --kv: run_kv puts each listed ticket at KV stage 0 through KVLedger.move only (FakeKV)."""
import contextlib
import io
import unittest
import warnings
from unittest import mock

from bifrost import cutover, kv_ledger
import kvfix

ROWS = [{"ticket": "1", "title": "a"}, {"ticket": "2", "title": "b", "old_merged": True}]


class KvCutover(unittest.TestCase):
    def setUp(self):
        self.k, self.log = kvfix.make({"1": {"row": 1, "stage": 2}, "2": {"row": 2, "stage": 7}}, by="cutover")

    def test_dry_describes_each_move_and_writes_nothing(self):
        code, lines = cutover.run_kv(self.k, ROWS)
        self.assertEqual(code, 0)
        self.assertTrue(any("KV stage 2 -> 0" in x for x in lines))
        self.assertTrue(any("KV stage 7 -> 0" in x for x in lines))
        self.assertEqual((self.k.kv_stage("1"), self.k.kv_stage("2")), (2, 7))
        self.assertEqual(kvfix.log_lines(self.log), [])

    def test_apply_writes_one_log_line_per_move(self):
        code, lines = cutover.run_kv(self.k, ROWS, apply=True)
        self.assertEqual(code, 0)
        self.assertEqual((self.k.kv_stage("1"), self.k.kv_stage("2")), (0, 0))
        self.assertEqual(len(kvfix.log_lines(self.log)), 2)
        self.assertTrue(any("NOT CHECKED" in x and "old_merged" in x for x in lines))

    def test_a_ticket_already_at_0_writes_nothing(self):
        k, log = kvfix.make({"1": {"row": 1, "stage": 0}})
        code, lines = cutover.run_kv(k, [{"ticket": "1"}], apply=True)
        self.assertEqual((code, kvfix.log_lines(log)), (0, []))

    def test_a_missing_row_is_not_checked_and_no_row_is_created(self):
        code, lines = cutover.run_kv(self.k, ROWS + [{"ticket": "99"}], apply=True)
        self.assertEqual(code, 1)
        self.assertTrue(any(x.startswith("NOT CHECKED: 99") for x in lines))
        self.assertIsNone(self.k.get("99"))
        self.assertEqual(len(kvfix.log_lines(self.log)), 2)

    def test_a_bad_list_writes_nothing(self):
        code, lines = cutover.run_kv(self.k, [{"ticket": "1"}, {"ticket": "1"}], apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(kvfix.log_lines(self.log), [])
        self.assertEqual(self.k.kv_stage("1"), 2)
        self.assertEqual(cutover.run_kv(self.k, ROWS, expect=5)[0], 2)

    def test_a_refusal_of_the_guard_is_not_bypassed(self):
        k, log = kvfix.make({"1": {"row": 1, "stage": 2}}, by="")
        code, lines = cutover.run_kv(k, [{"ticket": "1"}], apply=True)
        self.assertEqual(code, 1)
        self.assertTrue(any("REFUSED" in x for x in lines))
        self.assertEqual(k.kv_stage("1"), 2)

    def test_the_cli_with_kv_says_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)      # the fixture's own unclosed loop, not this CLI
            code = cutover.main(["rows.json", "--kv", "--ts", "1"])
        self.assertEqual((code, err.getvalue().strip()), (2, "NOT CHECKED: live KV not reachable: x"))


class SqliteUnchanged(unittest.TestCase):
    def test_run_and_check_still_write_to_sqlite(self):
        from bifrost import db
        con = db.migrate(db.connect())
        self.assertEqual(cutover.check(con, ROWS), [])
        out = cutover.run(con, ROWS, 1000)
        self.assertEqual((out["created"], out["old_merged"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
