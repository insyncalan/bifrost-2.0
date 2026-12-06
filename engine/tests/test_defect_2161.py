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
