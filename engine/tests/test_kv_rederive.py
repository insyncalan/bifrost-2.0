"""rederive --kv: the KV row has no event log, so there is nothing to re-derive: NOT CHECKED, exit 2, the KV untouched."""
import contextlib
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
from bifrost import rederive as MOD  # noqa: E402

WANT = "NOT CHECKED: the KV ledger holds no events (no READY_CHECK_PASSED body / QA_CHECK_RESULT per head): nothing to re-derive"


class Kv(unittest.TestCase):
    """run_kv of this tool reads nothing and writes nothing: the lines are built from the ticket list alone, so no store is passed."""

    def test_one_line_per_ticket_and_exit_2(self):
        code, lines = MOD.run_kv(None, ["1233", "1234"], apply=False)
        self.assertEqual(code, 2)
        self.assertEqual(lines, ["1233: " + WANT, "1234: " + WANT])

    def test_apply_changes_nothing_the_answer_is_the_same(self):
        self.assertEqual(MOD.run_kv(None, ["1233", "1234"], apply=True), MOD.run_kv(None, ["1233", "1234"], apply=False))      # no store is passed, so nothing can be written

    def test_no_ticket_no_line(self):
        self.assertEqual(MOD.run_kv(None, []), (2, []))

    def test_main_kv_flag(self):
        err = io.StringIO()
        opened = []

        class Handle:      # not a store: run_kv of this tool reads nothing from it, the CLI only has to open and close it
            def close(self):
                opened.append("closed")
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Handle()), contextlib.redirect_stderr(err):
            code = MOD.main(["--kv", "--ticket", "1233", "--apply"])
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue().splitlines(), ["1233: " + WANT])

    def test_main_kv_flag_not_reachable_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
            code = MOD.main(["--kv", "--ticket", "1233"])
        self.assertEqual((code, err.getvalue().strip()), (2, "NOT CHECKED: live KV not reachable: x"))

    def test_main_without_kv_still_needs_its_arguments(self):
        err = io.StringIO()      # row 2336 slice 6: was SystemExit (--db, --ts, --bodies required); now one NOT CHECKED line, exit 2, nothing opened
        with contextlib.redirect_stderr(err):
            self.assertEqual(MOD.main(["--ticket", "1233"]), 2)
        self.assertIn("NOT CHECKED: --kv is required", err.getvalue())


if __name__ == "__main__":
    unittest.main()
