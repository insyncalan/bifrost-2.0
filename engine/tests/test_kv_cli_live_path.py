"""The --kv CLI path of the 7 tools: open_live is called with the tool's own `by`, --db is never opened, and a NotChecked from open_live gives its one line on stderr and exit 2.
No store is built here: open_live is monkeypatched to raise, nothing else is faked."""
import contextlib
import io
import os
import sqlite3
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import audit_ready, back_move, cutover, intake_check, kv_ledger, rederive, seed_stage  # noqa: E402
import qa_submit  # noqa: E402

LINE = "NOT CHECKED: live KV not reachable: x"
CASES = [
    ("back-move", back_move.main, ["--kv", "--ticket", "1", "--to", "1"]),
    ("seed-stage", seed_stage.main, ["--kv", "--items", "ITEMS"]),
    ("cutover", cutover.main, ["--kv", "ROWS", "--ts", "1"]),
    ("intake-check", intake_check.main, ["--kv"]),
    ("audit-ready", audit_ready.main, ["--kv"]),
    ("rederive", rederive.main, ["--kv", "--ticket", "1"]),
    ("qa-submit", qa_submit.main, ["--kv", "--ticket", "1"]),
]


class CliLivePath(unittest.TestCase):
    def test_each_tool_opens_live_with_its_name_and_never_the_db(self):
        for by, main, argv in CASES:
            with self.subTest(tool=by):
                calls = []

                def boom(by, wo_dir=None):
                    calls.append(by)
                    raise kv_ledger.NotChecked(LINE)

                def no_db(*a, **k):
                    raise AssertionError("sqlite3.connect called in --kv mode")
                err, out = io.StringIO(), io.StringIO()
                with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", no_db), \
                        contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                    code = main(list(argv))
                self.assertEqual(calls, [by])
                self.assertEqual(code, 2)
                self.assertEqual(err.getvalue().strip(), LINE)
                self.assertEqual(out.getvalue(), "")

    def test_cli_open_prints_one_line_and_returns_none(self):
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", mock.Mock(side_effect=kv_ledger.NotChecked(LINE))), contextlib.redirect_stderr(err):
            self.assertIsNone(kv_ledger.cli_open("t"))
        self.assertEqual(err.getvalue(), LINE + "\n")


if __name__ == "__main__":
    unittest.main()
