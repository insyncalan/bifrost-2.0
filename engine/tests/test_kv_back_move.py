"""back_move --kv: the decision (plan_kv, kv_lines) over a row dict. PURE: no store. The apply path of run_kv is in engine/live_kv/check_moves.py."""
import contextlib
import io
import unittest
from unittest import mock

from bifrost import back_move as bm
from bifrost import kv_ledger


def row(stage, **kw):
    return dict({"row": 1, "stage": stage, "stage_numbering": 2, "title": "t"}, **kw)


class KvBackMove(unittest.TestCase):
    def test_dry_describes_the_move_and_writes_nothing(self):
        p = bm.plan_kv("1", row(5), "2")
        self.assertEqual(p["code"], 0)
        m = p["move"]
        self.assertEqual((m["frm"], m["to"], m["changed"]), (5, 2, True))
        lines = bm.kv_lines("1", m, apply=False)
        self.assertIn("1", lines[0])
        self.assertIn("KV stage 5 -> 2", lines[0])
        self.assertIn("not touched", lines[0])

    def test_apply_moves_and_writes_one_log_line(self):      # the plan keeps the other fields; the one log line is a live check
        m = bm.plan_kv("1", row(5), "1")["move"]
        self.assertEqual(m["new"], {"row": 1, "stage": 1, "stage_numbering": 2, "title": "t"})
        self.assertEqual(bm.kv_lines("1", m, apply=True), ["applied 1: KV stage 5 -> 1"])

    def test_a_forward_move_needs_done_check_and_then_goes_through(self):
        p = bm.plan_kv("2", row(3), "5")
        self.assertEqual(p["code"], 2)
        self.assertIn("NOT CHECKED", p["lines"][0])
        self.assertIsNone(p["move"])
        p = bm.plan_kv("2", row(3), "5", done_check="c1")
        self.assertEqual((p["code"], p["move"]), (2, None))
        p = bm.plan_kv("2", row(3), "4", done_check="c1")
        self.assertEqual((p["code"], p["move"]["to"]), (0, 4))
        self.assertIn("c1", p["move"]["reason"])
        self.assertEqual(bm.plan_kv("2", row(3), "5", done_check="  ")["code"], 2)

    def test_engine_3_4_4R_are_not_checked_and_write_nothing(self):      # name kept; ruling R1: only 4R from a row outside KV 3..6 is NOT CHECKED now
        p = bm.plan_kv("1", row(5), "4R", done_check="c")
        self.assertEqual(p["code"], 2)
        self.assertIn("NOT CHECKED", p["lines"][0])
        self.assertIsNone(p["move"])

    def test_engine_3_4_4R_move_with_a_sub_state(self):
        r = row(5)
        for step, want in (("3", (3, "qa")), ("4R", (4, "rework")), ("4", (4, "ready_to_merge"))):
            p = bm.plan_kv("1", r, step, done_check="c")
            self.assertEqual((p["code"], (p["move"]["to"], p["move"]["sub"])), (0, want))
            r = p["move"]["new"]
            self.assertEqual((r["stage"], r["sub_state"]), want)

    def test_a_missing_row_is_not_checked_and_writes_nothing(self):
        p = bm.plan_kv("99", None, "1")
        self.assertEqual(p["code"], 2)
        self.assertIn("NOT CHECKED", p["lines"][0])
        self.assertIn("no row", p["lines"][0])
        self.assertIsNone(p["move"])

    def test_already_there_writes_nothing(self):
        p = bm.plan_kv("1", row(5), "5", done_check="c")
        self.assertEqual((p["code"], p["move"]), (0, None))
        self.assertIn("nothing to do", p["lines"][0])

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
        err = io.StringIO()      # row 2336 slice 6: was SystemExit 2 (--db and --ts required); now a NOT CHECKED line, exit 2, nothing opened
        with contextlib.redirect_stderr(err):
            self.assertEqual(bm.main(["--ticket", "1", "--to", "1", "--ts", "5"]), 2)
        self.assertIn("NOT CHECKED: --kv is required", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(bm.main(["--db", "/nonexistent/l.db", "--ticket", "1", "--to", "1"]), 2)
        self.assertEqual(err.getvalue().strip(), bm.DB_RETIRED)

if __name__ == "__main__":
    unittest.main()
