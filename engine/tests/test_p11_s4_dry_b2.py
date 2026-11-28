"""P11 step B2 (docs/p11-cutover/steps.md), the check before B3: `cutover_day.py b2-no-writer LEDGER.db [--report DIR]` says whether a writer still has the ledger: a non-empty -wal or -shm
beside it, or a process holding the ledger, its -wal or its -shm open (read from /proc/PID/fd; the ledger is never opened as a database). Dry only, no --run; the only file it may write is one
report in the --report folder. Exit 0 no writer seen, 1 a writer, 2 NOT CHECKED. Fixture files are plain bytes. Run: cd engine/tests && python3 -m unittest test_p11_s4_dry_b2"""
import hashlib
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class B2(unittest.TestCase):
    def setUp(self):
        import cutover_day
        self.tool = cutover_day
        self.tmp = tempfile.TemporaryDirectory(prefix="s4b2-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "led").mkdir()
        (self.root / "rep").mkdir()
        self.ledger = self.root / "led" / "ledger.db"
        self.ledger.write_bytes(b"not a database, never opened")

    def hold(self, path):
        p = subprocess.Popen([sys.executable, "-c", "import sys,time;f=open(sys.argv[1],'rb');print('ready',flush=True);time.sleep(60)", str(path)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.assertEqual(p.stdout.readline().strip(), "ready")
        return p

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sqlite3, "connect", side_effect=AssertionError("a ledger was opened")):
            code = self.tool.main(["b2-no-writer"] + [str(a) for a in args])
        return code, out.getvalue()

    def test_a_ledger_nobody_holds_is_free_and_the_report_says_it_was_not_opened(self):
        before = sha(self.ledger)
        code, out = self.run_tool(self.ledger)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[:2], [f"OK b2-no-writer: no -wal or -shm with content and no process holds {self.ledger}", "dry run: ledger not opened, nothing written"])
        self.assertEqual(sha(self.ledger), before)

    def test_a_process_holding_the_ledger_open_is_a_writer(self):
        p = self.hold(self.ledger)
        code, out = self.run_tool(self.ledger)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[0], f"FAIL b2-no-writer: process {p.pid} holds {self.ledger} open")

    def test_a_process_holding_the_wal_open_is_a_writer(self):
        wal = Path(str(self.ledger) + "-wal")
        wal.write_bytes(b"")
        p = self.hold(wal)
        code, out = self.run_tool(self.ledger)
        self.assertEqual((code, out.splitlines()[0]), (1, f"FAIL b2-no-writer: process {p.pid} holds {wal} open"))

    def test_a_wal_or_shm_with_content_is_a_writer_and_an_empty_one_is_not(self):
        for suffix in ("-wal", "-shm"):
            with self.subTest(suffix):
                side = Path(str(self.ledger) + suffix)
                side.write_bytes(b"")
                self.assertEqual(self.run_tool(self.ledger)[0], 0)
                side.write_bytes(b"x" * 7)
                code, out = self.run_tool(self.ledger)
                self.assertEqual((code, out.splitlines()[0]), (1, f"FAIL b2-no-writer: {side} holds 7 byte(s)"))
                side.unlink()

    def test_a_missing_ledger_is_not_checked(self):
        code, out = self.run_tool(self.root / "led" / "none.db")
        self.assertEqual((code, out.splitlines()[0]), (2, f"NOT CHECKED b2-no-writer: {self.root / 'led' / 'none.db'} is not there"))

    def test_no_proc_is_not_checked(self):
        with mock.patch.object(os, "listdir", side_effect=FileNotFoundError("/proc")):
            code, out = self.run_tool(self.ledger)
        self.assertEqual((code, out.splitlines()[0]), (2, "NOT CHECKED b2-no-writer: /proc cannot be read, so no process can be ruled out"))

    def test_the_report_is_the_only_file_written_and_equals_what_was_printed(self):
        before = sha(self.ledger)
        code, out = self.run_tool(self.ledger, "--report", self.root / "rep")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in (self.root / "rep").iterdir()), ["b2-no-writer-report.txt"])
        self.assertEqual((self.root / "rep" / "b2-no-writer-report.txt").read_text(), out)
        self.assertEqual(sorted(p.name for p in (self.root / "led").iterdir()), ["ledger.db"])
        self.assertEqual(sha(self.ledger), before)

    def test_a_report_folder_in_the_ledgers_folder_is_refused(self):
        code, out = self.run_tool(self.ledger, "--report", self.root / "led")
        self.assertEqual(code, 2)
        self.assertTrue(out.startswith("NOT CHECKED: refused: the report folder "), out)
        self.assertEqual(sorted(p.name for p in (self.root / "led").iterdir()), ["ledger.db"])

    def test_there_is_no_run_flag(self):
        self.assertEqual(self.run_tool(self.ledger, "--run")[0], 2)


if __name__ == "__main__":
    unittest.main()
