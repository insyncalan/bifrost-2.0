"""cutover --kv: plan_kv / report_kv decide each move to KV stage 0 over row dicts. PURE: no store. The apply path of run_kv is in engine/live_kv/check_moves.py."""
import contextlib
import io
import unittest
from unittest import mock

from bifrost import cutover, kv_ledger

ROWS = [{"ticket": "1", "title": "a"}, {"ticket": "2", "title": "b", "old_merged": True}]
KV = {"1": {"row": 1, "stage": 2, "stage_numbering": 2}, "2": {"row": 2, "stage": 5, "stage_numbering": 2}}


def lines_of(rows, kv, apply=False, expect=None, failed=None):
    bad, entries = cutover.plan_kv(rows, kv, expect)
    if bad:
        return 2, bad
    return cutover.report_kv(entries, apply, failed)


class KvCutover(unittest.TestCase):
    def test_dry_describes_each_move_and_writes_nothing(self):
        code, lines = lines_of(ROWS, KV)
        self.assertEqual(code, 0)
        self.assertTrue(any("KV stage 2 -> 0" in x and "would move" in x for x in lines))
        self.assertTrue(any("KV stage 5 -> 0" in x for x in lines))
        self.assertIn("dry run: 2 moved", lines[-1])

    def test_apply_writes_one_log_line_per_move(self):      # two moves planned (the log lines are a live check) and the old_merged note stays
        bad, entries = cutover.plan_kv(ROWS, KV)
        self.assertEqual([e["kind"] for e in entries], ["move", "move"])
        code, lines = cutover.report_kv(entries, apply=True)
        self.assertEqual(code, 0)
        self.assertTrue(any(x.startswith("applied 1") for x in lines))
        self.assertTrue(any("NOT CHECKED" in x and "old_merged" in x for x in lines))
        self.assertIn("applied: 2 moved", lines[-1])

    def test_a_ticket_already_at_0_writes_nothing(self):
        bad, entries = cutover.plan_kv([{"ticket": "1"}], {"1": {"row": 1, "stage": 0, "stage_numbering": 2}})
        self.assertEqual([e["kind"] for e in entries], ["same"])
        code, lines = cutover.report_kv(entries, apply=True)
        self.assertEqual(code, 0)
        self.assertIn("nothing to do", lines[0])

    def test_a_missing_row_is_not_checked_and_no_row_is_created(self):
        bad, entries = cutover.plan_kv(ROWS + [{"ticket": "99"}], KV)
        self.assertEqual([e["kind"] for e in entries], ["move", "move", "nc"])
        code, lines = cutover.report_kv(entries, apply=True)
        self.assertEqual(code, 1)
        self.assertTrue(any(x.startswith("NOT CHECKED: 99") for x in lines))

    def test_a_bad_list_writes_nothing(self):
        code, lines = lines_of([{"ticket": "1"}, {"ticket": "1"}], KV, apply=True)
        self.assertEqual(code, 2)
        self.assertTrue(all(x.startswith("problem:") for x in lines))
        self.assertEqual(cutover.plan_kv(ROWS, KV, expect=5)[1], [])
        self.assertEqual(lines_of(ROWS, KV, expect=5)[0], 2)

    def test_a_write_the_io_part_could_not_do_replaces_the_move_in_the_report(self):      # the guard refusal itself is a live check; here only its report
        code, lines = lines_of([{"ticket": "1"}], KV, apply=True, failed={"1": ("refused", "no name")})
        self.assertEqual(code, 1)
        self.assertTrue(any("REFUSED" in x for x in lines))
        code, lines = lines_of([{"ticket": "1"}], KV, apply=True, failed={"1": ("nc", "OSError: x")})
        self.assertEqual(code, 1)
        self.assertTrue(any(x.startswith("NOT CHECKED: 1: the write failed") for x in lines))

    def test_the_cli_with_kv_says_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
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
