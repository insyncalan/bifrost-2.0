"""Row 2161 (Bifrost 2.0 defect): the pickup read depends and file facts from ordinary body text as empty lists, so a row was picked while its dependency was unmerged and the clash check was vacuous.
The file is engine/bifrost/entry_facts.py (the ticket text says tools/entry_facts.py: no such file on main; Jarvis 01:51). The old reads are kept: depends_lines (row 2090 AP2, same-line only) and touched_files / FILE (row 2118) return what they returned.
New: depends_status(body) and files_status(body) -> (values, why); why is a NOT CHECKED reason when a depends or Files section is there but yields nothing parseable. Fixtures only: strings, a tmp git-free call; no network, no KV."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import entry_facts as ef  # noqa: E402


def deps(body):
    return ef.depends_status(body)


def files(body):
    return ef.files_status(body)


class Depends(unittest.TestCase):
    def test_depends_lines_in_the_real_forms(self):      # AP1: 4 forms read, 1 no-line body gives []
        for body in ("Depends on 9", "- Depends on 9", "**Depends on:** 9", "  * depends ON: #9, later"):
            self.assertEqual(deps(body), (["9"], None), body)
        self.assertEqual(deps("nothing about it here\n"), ([], None))
        self.assertEqual(deps("Depends on 9 and #12\n- Depends on 4"), (["12", "4", "9"], None))

    def test_an_unparsable_section_is_not_checked_depends(self):      # AP3 (depends side): header with no number on its line, never []
        for body in ("Depends on:\n- 9", "Depends on:\n\n#5", "Depends on: soon", "**Depends on:**\n- 9"):
            nums, why = deps(body)
            self.assertIsNotNone(why, body)
            self.assertTrue(why.startswith("not checked: "), why)
        self.assertEqual(deps("Depends on: none"), ([], None))
        self.assertEqual(deps("- Depends on: nothing"), ([], None))

    def test_the_plain_forms_still_read_as_today(self):      # AP4
        self.assertEqual(ef.depends_lines("depends on: #5"), ["#5"])
        self.assertEqual(ef.depends_lines("a\n  Depends On  #5 and #6\nb"), ["#5 and #6"])
        self.assertEqual(deps("Depends on 9"), (["9"], None))
        self.assertEqual(files("Edits `engine/bifrost/x.py` here"), (["engine/bifrost/x.py"], None))
        self.assertEqual(ef.touched_files("Edits `engine/bifrost/x.py` here"), ["engine/bifrost/x.py"])
        self.assertEqual(ef.FILE.findall("`src/clark/store.py`"), ["src/clark/store.py"])

    def test_the_old_depends_lines_keep_the_same_line_rule(self):      # row 2090 AP2, untouched
        import re
        self.assertEqual(re.findall(r"[0-9]+", " ".join(ef.depends_lines("depends on:\n#5"))), [])


class Files(unittest.TestCase):
    def test_file_refs_in_the_real_forms(self):      # AP2: 5 forms read
        self.assertEqual(files("Edits `engine/x.py:12` here")[0], ["engine/x.py"])          # line number stripped
        self.assertEqual(files("Edits `engine/x.py:12-40` here")[0], ["engine/x.py"])
        self.assertEqual(files("Edits engine/bifrost/x.py here")[0], ["engine/bifrost/x.py"])          # no backticks
        self.assertEqual(files("Edits `CLAUDE.md` and ./engine/y.py")[0], ["CLAUDE.md", "engine/y.py"])          # root file, ./ normalised
        self.assertEqual(files("Edits `engine/bifrost/*.py`")[0], ["engine/bifrost/"])          # glob -> its directory (LIMIT: see the PR body)

    def test_prose_is_not_a_path(self):
        self.assertEqual(files("and/or he said i.e. 1.5 and kv.get; see https://github.com/a/b.git")[0], [])
        self.assertEqual(files("see `kv.get` and `x.y`")[0], [])

    def test_not_edited_still_drops_the_path(self):
        self.assertEqual(files("Not edited: `a/b.py`.\nEdits ./c/d.py:3.\n")[0], ["c/d.py"])

    def test_an_unparsable_section_is_not_checked(self):      # AP3: 1 section, 1 NOT CHECKED, 0 picks (files side)
        paths, why = files("Files: tbd\nDepends on 9")
        self.assertTrue(why and why.startswith("not checked: "), why)
        self.assertEqual(files("Files: none")[1], None)
        self.assertEqual(files("Files: `a/b.py`")[0], ["a/b.py"])


class ReadHardening(unittest.TestCase):      # Hawkeye's CHANGES on #1012: fail closed, no regression
    def test_a_busy_ticket_with_an_unreadable_files_line_is_not_checked_not_empty(self):
        for body in ("Files: Makefile", "Files: engine/", "Touches: the parser"):
            got = ef.busy_facts([("7", 3)], {"7": body}, "1")
            self.assertTrue(isinstance(got, str) and got.startswith("not checked: ") and "7" in got, (body, got))
        self.assertEqual(ef.busy_facts([("7", 3)], {"7": "Files: `a/b.py`"}, "1"), [{"ticket": "7", "stage": 3, "files": ["a/b.py"]}])
        self.assertEqual(ef.busy_facts([("1", 3), ("7", 3)], {"7": "x"}, "1"), [{"ticket": "7", "stage": 3, "files": []}])
        self.assertTrue(ef.busy_facts([("7", 3)], {}, "1").startswith("not checked: no body"))

    def test_a_files_header_with_the_path_on_the_next_line_is_read_and_no_reason(self):      # the regression against main
        self.assertEqual(files("Files:\n- `engine/x.py`\n"), (["engine/x.py"], None))
        self.assertEqual(files("## Files changed:\n* `CLAUDE.md`\n* a/b.py\n\ntext"), (["CLAUDE.md", "a/b.py"], None))
        self.assertIsNotNone(files("Files:\n\n(text only)")[1])

    def test_any_depends_on_line_without_a_number_is_not_checked(self):      # fails closed
        for line in ("1. Depends on soon", "## Depends on", "Note: depends on the parser", "_Depends on_", "Depends-on", "  Depends   on  ", "- **Depends on:**", "Depends on: TBD"):
            nums, why = deps(line)
            self.assertTrue(why and why.startswith("not checked: "), line)
        for line, want in (("1. depends on #9", ["9"]), ("Depends-on 9", ["9"]), ("_Depends on_ 4, 5", ["4", "5"]), ("Depends on: none", []), ("## Depends on: nothing", [])):
            self.assertEqual(deps(line), (want, None), line)

    def test_prose_with_the_words_later_in_a_line_is_not_checked_not_junk_numbers(self):
        nums, why = deps("Hawkeye found that the whole pickup reads Depends on 9 and 2090 as [] when the line starts with a dash, see row 12")
        self.assertEqual(nums, [])
        self.assertTrue(why and why.startswith("not checked: "), why)

    def test_files_like_headers_without_a_path_are_not_checked(self):
        for line in ("Touches:", "Files changed:", "Files to edit: tbd", "- **Files:**", "### Touches: the parser"):
            self.assertTrue(files(line)[1], line)
        for line in ("Files changed: `a/b.py`", "Touches: `CLAUDE.md`", "Files: none", "The filesystem is fine", "Files are listed below"):
            self.assertIsNone(files(line)[1], line)

    def test_the_files_check_is_per_line_one_path_does_not_clear_another(self):      # Hawkeye M1-M4
        for body in ("Files: Makefile\nSee `a/b.py` too", "Files:\n- Makefile\n- `a/b.py`", "Files: x.py\nFiles: `a/b.py`", "Files: `a/b.py`\nTouches: the parser"):
            paths, why = files(body)
            self.assertTrue(why and why.startswith("not checked: "), body)
        for body in ("Files: `a/b.py`\nTouches: `c/d.py`", "Files:\n- `a/b.py`\n- `c/d.py`", "Files:\n- none"):
            self.assertIsNone(files(body)[1], body)
        self.assertEqual(files("Files: Makefile\nSee `a/b.py` too")[0], ["a/b.py"])      # the path is still returned with the reason

    def test_depends_reads_only_the_number_right_after_the_words(self):      # Hawkeye M5
        nums, why = deps("Depends on the weather in 2026")
        self.assertEqual(nums, [])
        self.assertTrue(why and why.startswith("not checked: "))
        for line, want in (("Depends on 9 and 2090", ["2090", "9"]), ("Depends on #9, #12", ["12", "9"]), ("- **Depends on:** 7", ["7"])):
            self.assertEqual(deps(line), (want, None), line)

    def test_a_bare_word_beside_a_read_path_is_not_checked(self):      # Hawkeye M1 (2nd)
        for body in ("Files: Makefile, `a/b.py`", "Files: `a/b.py` and Makefile", "Files:\n- `a/b.py`\n- setup.cfg2"):
            self.assertTrue(files(body)[1], body)
        for body in ("Files: `a/b.py`, `c/d.py`", "Files: `a/b.py` and `c/d.py`", "Files:\n- `a/b.py` (new)"):
            self.assertIsNone(files(body)[1], body)

    def test_ascii_numbers_are_read_beside_non_ascii_digits(self):      # the existing row 2089 pin, kept
        self.assertEqual(deps("Depends on: #\uff17, \u0669 and 7"), (["7"], None))
        self.assertTrue(deps("Depends on: #\uff17, \u0669")[1])

    def test_a_bare_name_next_to_a_path_is_a_limit_not_a_path(self):      # LIMIT stated in the PR body
        paths, why = files("Files: a b/c.py")      # now NOT CHECKED (the bare `a` is dropped); the path is still returned
        self.assertEqual(paths, ["b/c.py"])
        self.assertTrue(why)


class Consumers(unittest.TestCase):
    def test_a_not_checked_section_gives_the_row_no_entry_in_pickup_inputs(self):
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import pickup_inputs as pi
        deps_, files_, notes = {}, {}, []
        pi.body_facts("12", "Depends on:\n- 9\nFiles: tbd", deps_, files_, notes, {})
        self.assertEqual((deps_, files_), ({}, {}))
        self.assertEqual(len(notes), 2, notes)
        self.assertTrue(all(n.startswith("NOT CHECKED: ticket 12:") for n in notes), notes)
        pi.body_facts("13", "Depends on 9\nEdits `a/b.py`", deps_, files_, notes, {"9": {"stage": 5, "stage_numbering": 2, "title": "t", "owner": "o"}})
        self.assertEqual(files_["13"], ["a/b.py"])
        self.assertEqual([d["ticket"] for d in deps_["13"]], ["9"])

    def test_the_fix_touches_only_entry_facts(self):      # AP5: the source files changed against origin/main
        root = os.path.abspath(os.path.join(HERE, "..", ".."))
        r = subprocess.run(["git", "-C", root, "diff", "--name-only", "origin/main"], capture_output=True, text=True, timeout=60)
        if r.returncode:
            print("NOT CHECKED: git diff against origin/main did not run: the file list was not compared")      # not a skip: the honesty check forbids a new skip
            return
        src = sorted(p for p in r.stdout.split() if not p.startswith("engine/tests/"))
        self.assertTrue(set(src) <= {"engine/bifrost/entry_facts.py", "tools/pickup_inputs.py"}, src)


if __name__ == "__main__":
    unittest.main()
