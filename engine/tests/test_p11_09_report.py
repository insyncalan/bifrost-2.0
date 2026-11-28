"""P11-09 (a), the part of the 7.2 report that does not depend on which module runs the compare: the report FILE written from a compare result
(engine/tools/mismatch_report.py). The result is the plain dict the tool documents (imported, duplicate, rejected, skipped, mismatches, rebuilt_equal); the tests
build it by hand, so nothing here imports or names the module that produces it. One test per behaviour of Done (a) of the row."""
import hashlib
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "tools"))

STDOUT_CAP_MISMATCHES, STDOUT_CAP_SKIPPED, MARGIN = 50, 40, 25      # the old stdout caps, held here as variables; the file must exceed both


def result(n_imported=7, n_duplicate=2, n_rejected=3, n_mismatch=0, n_skipped=0, rebuilt_equal=True, reason="no real release"):
    return {"imported": n_imported, "duplicate": n_duplicate, "rejected": [(9100 + i, "impossible stage") for i in range(n_rejected)],
            "skipped": [(9200 + i, reason) for i in range(n_skipped)],
            "mismatches": [(9300 + i, "stage", i, i + 1) for i in range(n_mismatch)], "rebuilt_equal": rebuilt_equal}


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file()}


class ReportFile(unittest.TestCase):
    def setUp(self):
        import mismatch_report
        self.tool = mismatch_report
        self.tmp = tempfile.TemporaryDirectory(prefix="p11-09-")
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "report"
        self.out.mkdir()

    def lines_of(self, res, rows_read=None):
        if rows_read is None:
            rows_read = res["imported"] + res["duplicate"] + len(res["rejected"]) + len(res["skipped"])
        path = self.tool.write(res, rows_read, self.out)
        text = path.read_text()
        self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"), "one final newline, no trailing blank line")
        return text.split("\n")[:-1]

    def test_7_2_file_is_complete_and_the_count_line_is_first_and_exact(self):
        n_m, n_s = STDOUT_CAP_MISMATCHES + MARGIN, STDOUT_CAP_SKIPPED + MARGIN
        res = result(n_mismatch=n_m, n_skipped=n_s, rebuilt_equal=False)
        lines = self.lines_of(res)
        self.assertEqual(len(lines), 1 + n_m + n_s, "every mismatch and every skipped row has a line: nothing is cut at a cap")
        self.assertEqual(lines[0], "rows_read=%d compared=12 imported=7 duplicate=2 rejected=3 skipped=%d mismatches=%d rebuilt_equal=False" % (12 + n_s, n_s, n_m))
        self.assertEqual(lines[1], "MISMATCH row=9300 field=stage old=0 new=1")
        self.assertEqual(lines[n_m], "MISMATCH row=%d field=stage old=%d new=%d" % (9300 + n_m - 1, n_m - 1, n_m))
        self.assertEqual(lines[n_m + 1], "SKIPPED row=9200 reason=no real release")
        self.assertEqual(lines[-1], "SKIPPED row=%d reason=no real release" % (9200 + n_s - 1))

    def test_7_2_rebuilt_equal_in_the_count_line_is_the_value_given(self):
        for flag in (True, False):
            self.assertTrue(self.lines_of(result(rebuilt_equal=flag))[0].endswith(" rebuilt_equal=%s" % flag), flag)

    def test_7_2_mismatch_lines_then_skipped_lines_and_no_other_line(self):
        lines = self.lines_of(result(n_mismatch=3, n_skipped=2))
        self.assertEqual([x.split()[0] for x in lines], ["rows_read=14"] + ["MISMATCH"] * 3 + ["SKIPPED"] * 2)
        self.assertNotIn("", lines, "no blank line")

    def test_7_2_a_result_with_nothing_to_list_is_the_count_line_alone(self):
        self.assertEqual(self.lines_of(result()), ["rows_read=12 compared=12 imported=7 duplicate=2 rejected=3 skipped=0 mismatches=0 rebuilt_equal=True"])

    def test_7_2_mismatch_values_are_shown_as_python_values(self):
        res = result()
        res["mismatches"] = [(9001, "title", "Old title", None), (9002, "stage", 3, "x y")]
        self.assertEqual(self.lines_of(res)[1:], ["MISMATCH row=9001 field=title old='Old title' new=None", "MISMATCH row=9002 field=stage old=3 new='x y'"])

    def test_7_2_every_skipped_row_has_its_reason_and_is_not_compared(self):
        res = result(n_skipped=0)
        res["skipped"] = [(9201, "no real release"), (9202, "backlog"), (9203, "line one\nline two\r\nthree")]
        lines = self.lines_of(res)
        self.assertEqual(lines[0], "rows_read=15 compared=12 imported=7 duplicate=2 rejected=3 skipped=3 mismatches=0 rebuilt_equal=True")
        self.assertEqual(lines[1:], ["SKIPPED row=9201 reason=no real release", "SKIPPED row=9202 reason=backlog",
                                     "SKIPPED row=9203 reason=line one line two three"], "one line per row, a reason with a line break stays on one line")
        self.assertFalse([x for x in lines if x.startswith("MISMATCH ")])

    def test_7_2_compared_is_imported_plus_duplicate_plus_rejected_and_skipped_are_apart(self):
        res = result(n_imported=10, n_duplicate=4, n_rejected=1, n_skipped=5)
        fields = dict(kv.split("=", 1) for kv in self.lines_of(res)[0].split())
        self.assertEqual((fields["compared"], fields["rows_read"], fields["rejected"], fields["skipped"]), ("15", "20", "1", "5"))

    def test_7_2_a_row_count_that_does_not_add_up_is_refused_and_nothing_is_written(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.write(result(n_skipped=2), 99, self.out)
        self.assertEqual(str(cm.exception), "rows_read 99 is not compared 12 + skipped 2")
        self.assertEqual(list(self.out.iterdir()), [])

    def test_7_2_the_run_writes_only_the_report_file_and_opens_no_database(self):
        inp = Path(self.tmp.name) / "in"
        inp.mkdir()
        (inp / "rows.json").write_text('[{"row": 1}]')
        db = inp / "scratch.db"
        c = sqlite3.connect(str(db))
        c.execute("create table t(x)")
        c.commit()
        c.close()
        before, targets, real = tree(inp), [], sqlite3.connect

        def spy(target, *a, **k):
            targets.append(target)
            return real(target, *a, **k)
        sqlite3.connect = spy
        try:
            path = self.tool.write(result(n_mismatch=2, n_skipped=1), 13, self.out)
        finally:
            sqlite3.connect = real
        self.assertEqual(tree(inp), before, "every input file is sha256-identical")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [path.name], "only the report file is in the report folder")
        self.assertEqual(path.name, "mismatch-report.txt")
        self.assertEqual(targets, [], "the tool opens no database")

    def test_7_2_a_second_write_replaces_the_file_it_does_not_append(self):
        first = result(n_mismatch=3, n_skipped=2)
        second = result(n_imported=1, n_duplicate=0, n_rejected=0)
        self.tool.write(first, 14, self.out)
        path = self.tool.write(second, 1, self.out)
        want = b"rows_read=1 compared=1 imported=1 duplicate=0 rejected=0 skipped=0 mismatches=0 rebuilt_equal=True\n"
        self.assertEqual(path.read_bytes(), want, "the file is the second write only")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mismatch-report.txt"], "no backup file")

    def test_7_2_non_ascii_text_is_written_as_utf_8_bytes(self):
        res = result()
        res["mismatches"] = [(9001, "title", "caf\u00e9 \u65e5\u672c", "\U0001f600")]
        res["skipped"] = [(9201, "r\u00e9sum\u00e9 \u65e5\u672c \U0001f600")]
        path = self.tool.write(res, 13, self.out)
        want = ("rows_read=13 compared=12 imported=7 duplicate=2 rejected=3 skipped=1 mismatches=1 rebuilt_equal=True\n"
                "MISMATCH row=9001 field=title old='caf\u00e9 \u65e5\u672c' new='\U0001f600'\n"
                "SKIPPED row=9201 reason=r\u00e9sum\u00e9 \u65e5\u672c \U0001f600\n").encode("utf-8")
        self.assertEqual(path.read_bytes(), want, "the bytes on disk are UTF-8, whatever the locale")

    def test_7_2_an_old_or_new_value_whose_repr_has_a_line_break_cannot_forge_a_line(self):
        class Odd:
            def __repr__(self):
                return "Odd(\nMISMATCH row=1)"
        res = result()
        res["mismatches"] = [(9001, "stage", Odd(), Odd())]
        lines = self.lines_of(res)
        self.assertEqual(lines[1:], ["MISMATCH row=9001 field=stage old=Odd( MISMATCH row=1) new=Odd( MISMATCH row=1)"])

    def test_7_2_a_value_with_a_line_break_cannot_forge_a_line(self):
        res = result(n_skipped=1)
        res["mismatches"] = [("9001\nMISMATCH row=1", "x\nMISMATCH row=2 field=y old=0 new=1", "o\nld", "n\r\new")]
        res["skipped"] = [("9201\nSKIPPED row=7 reason=forged", "a\nb")]
        lines = self.lines_of(res, 13)
        self.assertEqual(len(lines), 1 + 1 + 1, "count line + n_mismatch + n_skipped, nothing more")
        self.assertEqual(lines[1], "MISMATCH row=9001 MISMATCH row=1 field=x MISMATCH row=2 field=y old=0 new=1 old='o\\nld' new='n\\r\\new'")
        self.assertEqual(lines[2], "SKIPPED row=9201 SKIPPED row=7 reason=forged reason=a b")

    def test_7_2_control_characters_are_written_escaped_not_raw(self):
        res = result(n_skipped=1)
        res["mismatches"] = [("r\x00w", "f\x1b[31m", "o\x7fld", "n\x00\x1b\x7f")]
        res["skipped"] = [("s\x1b", "re\x00as\x7fon")]
        path = self.tool.write(res, 13, self.out)
        text = path.read_bytes().decode("utf-8")
        self.assertEqual(text.split("\n")[1:3], ["MISMATCH row=r\\x00w field=f\\x1b[31m old='o\\x7fld' new='n\\x00\\x1b\\x7f'", "SKIPPED row=s\\x1b reason=re\\x00as\\x7fon"])
        self.assertEqual([c for c in text if c != "\n" and (ord(c) < 32 or ord(c) == 127)], [], "no raw control character in the file")

    def test_7_2_every_kind_of_white_space_and_line_separator_cannot_forge_a_line(self):
        for ch in ("\t", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x1f", "\x85", "\u2028", "\u2029", "\r", "\n", "\r\n"):
            with self.subTest(char=repr(ch)):
                class Odd:
                    def __repr__(self):
                        return "Odd(%sMISMATCH row=1)" % ch
                res = result(n_skipped=1)
                res["mismatches"] = [("9%sMISMATCH row=1" % ch, "f%sx" % ch, Odd(), Odd())]
                res["skipped"] = [("9201%sSKIPPED row=7" % ch, "a%sb" % ch)]
                text = self.tool.write(res, 13, self.out).read_bytes().decode("utf-8")
                self.assertEqual(text.count("\n"), 1 + 1 + 1, "count line + n_mismatch + n_skipped, nothing more")
                lines = text.split("\n")
                self.assertEqual(lines[1], "MISMATCH row=9 MISMATCH row=1 field=f x old=Odd( MISMATCH row=1) new=Odd( MISMATCH row=1)")
                self.assertEqual(lines[2], "SKIPPED row=9201 SKIPPED row=7 reason=a b")

    def test_7_2_a_long_value_is_written_whole_nothing_is_cut(self):
        v = "".join(chr(65 + i % 26) for i in range(60))
        res = result(n_skipped=1, reason=v)
        res["mismatches"] = [(v, v, v, v)]
        lines = self.lines_of(res, 13)
        self.assertEqual(lines[1], "MISMATCH row=%s field=%s old=%r new=%r" % (v, v, v, v))
        self.assertEqual(lines[2], "SKIPPED row=9200 reason=%s" % v)

    def test_7_2_the_temp_file_is_made_in_the_report_folder(self):
        moves = []
        real = os.replace

        def spy(src, dst):
            moves.append((Path(src).parent, Path(dst)))
            return real(src, dst)
        os.replace = spy
        try:
            self.tool.write(result(), 12, self.out)
        finally:
            os.replace = real
        self.assertEqual(moves, [(self.out, self.out / "mismatch-report.txt")])

    def test_7_2_a_symlinked_report_is_replaced_not_written_through(self):
        target = Path(self.tmp.name) / "elsewhere.txt"
        target.write_text("KEEP\n")
        link = self.out / "mismatch-report.txt"
        link.symlink_to(target)
        self.tool.write(result(), 12, self.out)
        self.assertEqual(target.read_text(), "KEEP\n", "the link target is untouched")
        self.assertFalse(link.is_symlink(), "the link is replaced by a regular file")
        self.assertTrue(link.read_text().startswith("rows_read=12 "))

    def test_7_2_the_report_file_is_mode_0600(self):
        path = self.tool.write(result(), 12, self.out)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_7_2_a_keyboard_interrupt_during_the_move_leaves_the_old_report_and_no_temp_file(self):
        self.tool.write(result(n_mismatch=2), 12, self.out)
        before = (self.out / "mismatch-report.txt").read_bytes()
        real = os.replace

        def boom(*a, **k):
            raise KeyboardInterrupt
        os.replace = boom
        try:
            with self.assertRaises(KeyboardInterrupt):
                self.tool.write(result(), 12, self.out)
        finally:
            os.replace = real
        self.assertEqual((self.out / "mismatch-report.txt").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mismatch-report.txt"], "no temp file left behind")

    def test_7_2_the_temp_file_is_written_whole_first_and_the_report_is_untouched_until_the_move(self):
        self.tool.write(result(n_mismatch=2), 12, self.out)
        report = self.out / "mismatch-report.txt"
        before = report.read_bytes()
        seen = []
        real = os.replace

        def spy(src, dst):
            seen.append((Path(src).read_bytes(), report.read_bytes()))
            return real(src, dst)
        os.replace = spy
        try:
            self.tool.write(result(n_skipped=1), 13, self.out)
        finally:
            os.replace = real
        self.assertEqual(len(seen), 1)
        temp_bytes, report_bytes = seen[0]
        self.assertEqual(report_bytes, before, "the report is not opened for writing before the move")
        self.assertTrue(temp_bytes.startswith(b"rows_read=13 ") and temp_bytes.endswith(b"SKIPPED row=9200 reason=no real release\n"), "the temp file is complete at the move")
        self.assertEqual(report.read_bytes(), temp_bytes)

    def test_7_2_a_list_that_is_none_or_a_number_raises_type_error_and_writes_nothing(self):
        for key in ("rejected", "skipped", "mismatches"):
            for bad in (None, 5):
                res = result()
                res[key] = bad
                with self.assertRaises(TypeError, msg="%s=%r" % (key, bad)):
                    self.tool.write(res, 12, self.out)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_7_2_a_text_that_cannot_be_utf_8_is_refused_and_the_old_report_stays_byte_identical(self):
        self.tool.write(result(n_mismatch=2), 12, self.out)
        before = (self.out / "mismatch-report.txt").read_bytes()
        res = result(n_skipped=1, reason="bad \ud800 surrogate")
        with self.assertRaises(UnicodeEncodeError):
            self.tool.write(res, 13, self.out)
        self.assertEqual((self.out / "mismatch-report.txt").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mismatch-report.txt"], "no temp file left behind")

    def test_7_2_a_failed_move_leaves_the_old_report_and_no_temp_file(self):
        self.tool.write(result(n_mismatch=2), 12, self.out)
        before = (self.out / "mismatch-report.txt").read_bytes()
        real = os.replace

        def boom(*a, **k):
            raise OSError("no move")
        os.replace = boom
        try:
            with self.assertRaises(OSError):
                self.tool.write(result(), 12, self.out)
        finally:
            os.replace = real
        self.assertEqual((self.out / "mismatch-report.txt").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mismatch-report.txt"], "no temp file left behind")

    def test_7_2_a_successful_write_leaves_only_the_report_file(self):
        self.tool.write(result(n_skipped=1), 13, self.out)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["mismatch-report.txt"])

    def test_7_2_a_rows_read_smaller_than_compared_plus_skipped_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.write(result(n_skipped=2), 13, self.out)
        self.assertEqual(str(cm.exception), "rows_read 13 is not compared 12 + skipped 2")
        self.assertEqual(list(self.out.iterdir()), [])

    def test_7_2_rebuilt_equal_must_be_a_bool(self):
        for bad in (1, 0, "yes", None):
            with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                self.tool.write(result(rebuilt_equal=bad), 12, self.out)
            self.assertEqual(str(cm.exception), "rebuilt_equal must be True or False, got %r" % (bad,))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_7_2_counts_must_be_whole_non_negative_numbers_and_not_bool(self):
        cases = [("imported", True), ("imported", 7.0), ("imported", -1), ("duplicate", False), ("duplicate", 2.5), ("duplicate", -2)]
        for key, bad in cases:
            res = result()
            res[key] = bad
            with self.assertRaises(ValueError, msg="%s=%r" % (key, bad)) as cm:
                self.tool.write(res, 12, self.out)
            self.assertEqual(str(cm.exception), "%s must be a whole number of 0 or more, got %r" % (key, bad))
        for bad in (True, 12.0, -12):
            with self.assertRaises(ValueError, msg="rows_read=%r" % (bad,)) as cm:
                self.tool.write(result(), bad, self.out)
            self.assertEqual(str(cm.exception), "rows_read must be a whole number of 0 or more, got %r" % (bad,))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_7_2_a_folder_that_is_not_there_is_an_error_not_a_made_folder(self):
        gone = Path(self.tmp.name) / "nope"
        with self.assertRaises(FileNotFoundError) as cm:
            self.tool.write(result(), 12, gone)
        self.assertEqual(str(cm.exception), "the report folder is not there: %s" % gone)
        self.assertFalse(gone.exists())


if __name__ == "__main__":
    unittest.main()
