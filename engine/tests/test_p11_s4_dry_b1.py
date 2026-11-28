"""P11 step B1 (docs/p11-cutover/steps.md), the export part: `cutover_day.py b1-export-count EXPORT.json [--expect N] [--report DIR]` reads the Active Sprint export saved as a JSON list,
counts its rows and checks the list is well formed. Dry only: no --run, no ledger opened, the only thing it may write is one report file in the --report folder.
Exit 0 ok, 1 differs, 2 NOT CHECKED. Unit tests on fixture files; no callee (importer or cutover) is run. Run: cd engine/tests && python3 -m unittest test_p11_s4_dry_b1"""
import hashlib
import io
import json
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


class B1(unittest.TestCase):
    def setUp(self):
        import cutover_day
        self.tool = cutover_day
        self.tmp = tempfile.TemporaryDirectory(prefix="s4b1-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "in").mkdir()
        (self.root / "rep").mkdir()
        self.export = self.root / "in" / "active-sprint.json"
        self.put([{"row": i, "title": "t%d" % i} for i in range(1, 34)])

    def put(self, obj, raw=None):
        self.export.write_text(raw if raw is not None else json.dumps(obj))

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(sqlite3, "connect", side_effect=AssertionError("a ledger was opened")):
            code = self.tool.main(["b1-export-count"] + [str(a) for a in args])
        return code, out.getvalue()

    def test_a_good_export_is_counted_and_says_the_ledger_was_not_opened(self):
        before = sha(self.export)
        code, out = self.run_tool(self.export)
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [f"OK b1-export-count: 33 row(s) in {self.export}", "dry run: ledger not opened, nothing written"])
        self.assertEqual(sha(self.export), before)

    def test_expect_equal_is_ok_and_unequal_is_a_difference(self):
        code, out = self.run_tool(self.export, "--expect", 33)
        self.assertEqual((code, out.splitlines()[0]), (0, f"OK b1-export-count: 33 row(s) in {self.export}"))
        code, out = self.run_tool(self.export, "--expect", 32)
        self.assertEqual((code, out.splitlines()[0]), (1, f"FAIL b1-export-count: the export holds 33 row(s), expected 32"))

    def test_a_row_number_twice_is_a_difference(self):
        self.put([{"row": 1, "title": "a"}, {"row": 2, "title": "b"}, {"row": 1, "title": "c"}])
        code, out = self.run_tool(self.export)
        self.assertEqual((code, out.splitlines()[0]), (1, "FAIL b1-export-count: row 1 is in the export 2 times"))

    def test_what_cannot_be_counted_is_not_checked(self):
        cases = {"not json": ("{", f"NOT CHECKED b1-export-count: {self.export} is not JSON"),
                 "not a list": ('{"a": 1}', f"NOT CHECKED b1-export-count: {self.export} is not a JSON list"),
                 "item not an object": ("[1, 2]", f"NOT CHECKED b1-export-count: item 1 of {self.export} is not an object"),
                 "empty": ("[]", f"NOT CHECKED b1-export-count: {self.export} holds 0 rows")}
        for name, (raw, line) in cases.items():
            with self.subTest(name):
                self.put(None, raw)
                code, out = self.run_tool(self.export)
                self.assertEqual((code, out.splitlines()[0]), (2, line))
        code, out = self.run_tool(self.root / "none.json")
        self.assertEqual((code, out.splitlines()[0]), (2, f"NOT CHECKED b1-export-count: {self.root / 'none.json'} is not there"))

    def test_the_report_is_the_only_file_written_and_equals_what_was_printed(self):
        before = sha(self.export)
        code, out = self.run_tool(self.export, "--expect", 32, "--report", self.root / "rep")
        self.assertEqual(code, 1)
        files = sorted(p.name for p in (self.root / "rep").iterdir())
        self.assertEqual(files, ["b1-export-count-report.txt"])
        self.assertEqual((self.root / "rep" / files[0]).read_text(), out)
        self.assertEqual(sorted(p.name for p in (self.root / "in").iterdir()), ["active-sprint.json"])
        self.assertEqual(sha(self.export), before)

    def test_a_report_folder_inside_the_exports_folder_is_refused_and_nothing_is_written(self):
        code, out = self.run_tool(self.export, "--report", self.root / "in" / "sub")
        self.assertEqual(code, 2)
        self.assertTrue(out.startswith("NOT CHECKED: refused: the report folder "), out)
        self.assertEqual(sorted(p.name for p in (self.root / "in").iterdir()), ["active-sprint.json"])

    def test_there_is_no_run_flag(self):
        code, _ = self.run_tool(self.export, "--run")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
