"""dume rebuild with any flag used to open a Gateway and rewrite ticket_state from the plain fold (it lost keys the log carries). It now refuses (exit 2, nothing written)
unless --write-table is given. Flag-free rebuild (A4 dry) and rebuild --out NEW work as before. Temp files only; no real ledger.
Run: cd engine && python3 -m unittest tests.test_p11_block_legacy_rebuild"""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import dume, ledger_check, seed  # noqa: E402

ROWS = [{"row": 1001, "stage": 2, "release": "1.3", "owner": "cap", "hold": "", "pr": None, "title": "one", "src": "x", "ts": 1},
        {"row": 1002, "stage": 4, "release": "1.3", "owner": "stark", "hold": "", "pr": 11, "title": "two", "src": "x", "ts": 1}]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = dume.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class BlockLegacyRebuild(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        src, self.db = os.path.join(self.d.name, "list.json"), os.path.join(self.d.name, "ledger.db")
        with open(src, "w") as f:
            json.dump({"at": 1, "names": ["Not started"], "stage0_name": "Ticket review", "rows": ROWS}, f)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(seed.main([src, "--ledger", self.db, "--apply"]), 0)

    def tables(self):
        con = sqlite3.connect(self.db)
        try:
            return tuple(con.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in ("ticket_state", "event_log"))
        finally:
            con.close()

    def test_1_rebuild_with_a_flag_is_refused_and_writes_nothing(self):
        before = self.tables()
        self.assertTrue(before[0] and before[1])
        for flags in (["--no-catch-up"], ["--bogus"], ["--no-catch-up", "--bogus"]):
            code, out, err = run(self.db, "rebuild", *flags)
            self.assertEqual(code, 2, (flags, out, err))
            self.assertIn("REFUSED", out + err)
            self.assertEqual(self.tables(), before, flags)

    def test_2_flag_free_rebuild_is_still_the_a4_dry_run(self):
        before = self.tables()
        code, out, err = run(self.db, "rebuild")
        self.assertEqual(code, ledger_check.rebuild(self.db, None)["code"], out + err)         # a seeded table differs from the log: exit 1 today, same as the A4 check itself
        self.assertIn("dry, nothing kept", out)
        self.assertNotIn("REFUSED", out + err)
        self.assertEqual(self.tables(), before)

    def test_3_rebuild_out_still_makes_a_new_file(self):
        new = os.path.join(self.d.name, "new.db")
        code, out, err = run(self.db, "rebuild", "--out", new)
        self.assertIn(code, (0, 1), out + err)
        self.assertIn(f"written to {new}", out)
        self.assertTrue(os.path.isfile(new))
        self.assertNotIn("REFUSED", out + err)

    def test_4_write_table_still_does_the_old_rewrite_and_says_so(self):
        code, out, err = run(self.db, "rebuild", "--write-table")
        self.assertIn(code, (0, 1), out + err)
        self.assertNotIn("REFUSED", out + err)
        self.assertRegex(out, r"^rebuild: \d+ ticket\(s\), ")
        self.assertIn("ticket_state rewritten", out)

    def test_5_usage_names_the_refusal_and_the_opt_in(self):
        code, out, err = run(self.db, "nonsense")
        self.assertEqual(code, 2)
        self.assertIn("--write-table", err)
        self.assertIn("refused", err.lower())

    def test_6_cutover_day_runs_rebuild_flag_free(self):
        from unittest import mock
        from tools import cutover_day
        seen = {}

        def fake(argv, **kw):
            seen[argv[4]] = list(argv)
            return mock.Mock(returncode=0, stdout="x\n", stderr="")
        with mock.patch.object(cutover_day.subprocess, "run", fake):
            cutover_day._dume("python3", self.db, "rebuild")
            cutover_day._dume("python3", self.db, "checksum")
        self.assertEqual(seen["rebuild"][-2:], [self.db, "rebuild"])              # the A4 form: no flag at all
        self.assertEqual(seen["checksum"][-1], "--no-catch-up")                   # the read-only flag stays on the other calls


if __name__ == "__main__":
    unittest.main()
