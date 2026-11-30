"""--kv together with --db is refused before anything is opened: one line on stderr, exit 2 (as pickup_path), no KV, no sqlite. Pure: open_live and sqlite3.connect raise if touched."""
import contextlib
import io
import os
import sqlite3
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import (audit_ready, back_move, cutover, intake_check, kv_ledger, rederive, seed_stage)  # noqa: E402
import pickup_path  # noqa: E402
import qa_submit  # noqa: E402

LINE = "REFUSED: --kv reads the live KV; --db is not used with it"


def boom(*a, **k):
    raise AssertionError("opened")


class Helper(unittest.TestCase):
    def test_both_given_is_refused(self):
        self.assertEqual(kv_ledger.refuse_db_with_kv(True, "x.sqlite"), LINE)

    def test_one_or_none_is_not_refused(self):
        for kv, db in ((True, None), (True, ""), (False, "x.sqlite"), (False, None)):
            self.assertIsNone(kv_ledger.refuse_db_with_kv(kv, db))

    def test_same_exit_code_as_pickup_path(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = pickup_path.main_kv(mock.Mock(db="x", submit=False))
        self.assertEqual(rc, 2)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(kv_ledger.refuse_cli(True, "x"), 2)
        self.assertEqual(err.getvalue(), LINE + "\n")


CLIS = {
    "back_move": (back_move.main, ["--ticket", "1", "--to", "2"]),
    "seed_stage": (seed_stage.main, ["--items", "1:1"]),
    "cutover": (cutover.main, ["1"]),
    "intake_check": (intake_check.main, []),
    "audit_ready": (audit_ready.main, []),
    "rederive": (rederive.main, ["--ticket", "1"]),
    "qa_submit": (qa_submit.main, ["--ticket", "1"]),
}


class Cli(unittest.TestCase):
    pass


def make(name, main, args):
    def t(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(args + ["--kv", "--db", "x.sqlite"])
        self.assertEqual(rc, 2, err.getvalue())
        self.assertEqual(err.getvalue().strip().splitlines(), [LINE])
        self.assertEqual(out.getvalue(), "")
    return t


for _n, (_m, _a) in CLIS.items():
    setattr(Cli, "test_%s_refuses_kv_with_db" % _n, make(_n, _m, _a))

if __name__ == "__main__":
    unittest.main()
