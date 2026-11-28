"""P11 step B3 (docs/p11-cutover/steps.md), "the old NATS ledger set read-only": `cutover_day.py b3-readonly FILE [FILE...] [--report DIR]` says for each named file whether any write bit is set
(the file mode is read with stat; no file is opened, no ledger is opened as a database). Dry only, no --run; the only file it may write is one report in the --report folder.
Exit 0 all read-only, 1 a file is writable, 2 NOT CHECKED (a missing file; a FAIL elsewhere wins). Run: cd engine/tests && python3 -m unittest test_p11_s4_dry_b3"""
import hashlib
import io
import os
import sqlite3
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


class B3(unittest.TestCase):
    def setUp(self):
        import cutover_day
        self.tool = cutover_day
        self.tmp = tempfile.TemporaryDirectory(prefix="s4b3-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "old").mkdir()
        (self.root / "rep").mkdir()
        self.a, self.b = self.root / "old" / "nats.db", self.root / "old" / "nats.db.backup.jsonl"
        for p in (self.a, self.b):
            p.write_bytes(b"old " + p.name.encode())
            p.chmod(0o444)

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sqlite3, "connect", side_effect=AssertionError("a ledger was opened")):
            code = self.tool.main(["b3-readonly"] + [str(a) for a in args])
        return code, out.getvalue()

    def test_a_read_only_set_is_ok_and_the_files_are_unchanged(self):
        before = (sha(self.a), sha(self.b), self.a.stat().st_mode, self.b.stat().st_mode)
        code, out = self.run_tool(self.a, self.b)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [f"OK b3-readonly: {self.a} mode 0444", f"OK b3-readonly: {self.b} mode 0444", "dry run: ledger not opened, nothing written"])
        self.assertEqual((sha(self.a), sha(self.b), self.a.stat().st_mode, self.b.stat().st_mode), before)

    def test_any_write_bit_is_a_difference_and_names_the_file_and_mode(self):
        self.b.chmod(0o464)
        code, out = self.run_tool(self.a, self.b)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[:2], [f"OK b3-readonly: {self.a} mode 0444", f"FAIL b3-readonly: {self.b} is writable, mode 0464"])

    def test_a_missing_file_is_not_checked_and_a_fail_still_wins(self):
        none = self.root / "old" / "none.db"
        code, out = self.run_tool(self.a, none)
        self.assertEqual((code, out.splitlines()[1]), (2, f"NOT CHECKED b3-readonly: {none} is not there"))
        self.a.chmod(0o644)
        self.assertEqual(self.run_tool(self.a, none)[0], 1)

    def test_a_link_is_judged_by_the_file_it_points_to(self):
        link = self.root / "old" / "link.db"
        link.symlink_to(self.a)
        self.a.chmod(0o644)
        code, out = self.run_tool(link)
        self.assertEqual((code, out.splitlines()[0]), (1, f"FAIL b3-readonly: {link} is writable, mode 0644"))

    def test_the_report_is_the_only_file_written_and_equals_what_was_printed(self):
        code, out = self.run_tool(self.a, self.b, "--report", self.root / "rep")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in (self.root / "rep").iterdir()), ["b3-readonly-report.txt"])
        self.assertEqual((self.root / "rep" / "b3-readonly-report.txt").read_text(), out)
        self.assertEqual(sorted(p.name for p in (self.root / "old").iterdir()), ["nats.db", "nats.db.backup.jsonl"])

    def test_a_report_folder_in_a_named_files_folder_is_refused(self):
        code, out = self.run_tool(self.a, "--report", self.root / "old")
        self.assertEqual(code, 2)
        self.assertTrue(out.startswith("NOT CHECKED: refused: the report folder "), out)
        self.assertEqual(sorted(p.name for p in (self.root / "old").iterdir()), ["nats.db", "nats.db.backup.jsonl"])

    def test_there_is_no_run_flag(self):
        self.assertEqual(self.run_tool(self.a, "--run")[0], 2)


if __name__ == "__main__":
    unittest.main()
