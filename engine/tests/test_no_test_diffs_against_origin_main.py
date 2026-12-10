"""Row 2318: no test may run `git diff` against an origin/* ref.

Such a test checks the scope of a PR, not what the code does; it is red only
where the ref exists and fails every later PR (row 2166 guard, retired).
It fails only on NEW files: the three older tests below are allow-listed by exact
name (Romanoff R4 16:48, WO-M60833: do not retire 2233 / 2236 / sweep_tick).
"""
import os
import ast
import io
import re
import tempfile
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SELF = Path(__file__).name
WINDOW = 3      # lines either side: argument lists are often split over lines
ORIGIN = re.compile(r"origin/")
DIFF = re.compile(r"\bdiff\b")
# Exactly these files, no wildcard. Each line is the true reason the call is there.
# A test that is retired or cleaned loses its call: the stale line then fails the
# allow-list test below and must be removed.
ALLOWED = {
    "test_defect_2233.py": "changed(): git diff -U0 against the merge-base of HEAD and origin/main, used by its own checks",
    "test_defect_2236.py": "test_the_existing_pickup_tests_pass_unedited: git diff --name-only origin/main on three pickup test files",
    "test_g11_sweep_tick.py": "test_runner_and_rules_unchanged_and_doc_exists: git diff -U0 origin/main on the runner test",
}
GIT = re.compile(r"\bgit\b|GitPython|dulwich|\.diff\(", re.I)


def test_files(root=ROOT):
    """engine/tests/*.py plus the tests under tools/ and tower-patch/."""
    out = sorted((root / "engine" / "tests").glob("*.py"))
    for sub in ("tools", "tower-patch"):
        d = root / sub
        if d.is_dir():
            out += sorted(p for p in d.glob("*.py") if "test" in p.name)
    return [p for p in out if p.name != SELF]


def code_lines(text):
    """The file's lines with comments and docstrings blanked (they only talk about a diff)."""
    lines = text.splitlines()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                r, c = tok.start[0] - 1, tok.start[1]
                lines[r] = lines[r][:c]
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Expr) and isinstance(getattr(node, "value", None), ast.Constant) and isinstance(node.value.value, str):
                for r in range(node.lineno - 1, node.end_lineno):
                    lines[r] = ""
    except (SyntaxError, tokenize.TokenError, ValueError):
        pass
    return lines


def scan(paths):
    """Return ['path:line'] for each line naming an origin/ ref near a git diff call."""
    hits = []
    for p in paths:
        lines = code_lines(Path(p).read_text(encoding="utf-8", errors="replace"))
        for i, line in enumerate(lines):
            if not ORIGIN.search(line):
                continue
            near = "\n".join(lines[max(0, i - WINDOW):i + WINDOW + 1])
            if DIFF.search(near) and GIT.search(near):
                hits.append("%s:%d" % (p, i + 1))
    return hits


def flagged(paths, allowed=ALLOWED):
    """scan() without the allow-listed files (matched by exact file name)."""
    return scan([p for p in paths if Path(p).name not in allowed])


class NoTestDiffsAgainstOriginMain(unittest.TestCase):
    def test_no_test_runs_git_diff_against_an_origin_ref(self):
        files = test_files()
        self.assertTrue(files)
        hits = flagged(files)
        self.assertEqual(hits, [], "a test runs git diff against an origin ref: %s" % ", ".join(hits))

    def test_the_scan_names_a_file_that_runs_such_a_diff(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "test_bad.py")
            Path(bad).write_text(
                "import subprocess\n"
                "def test_x():\n"
                "    subprocess.run(['git', 'diff', '--name-only', 'origin/main'])\n")
            sneaky = os.path.join(d, "test_bad2.py")
            Path(sneaky).write_text('import os\nos.system("git diff --stat origin/release")\n')
            good = os.path.join(d, "test_good.py")
            Path(good).write_text("import subprocess\nsubprocess.run(['git', 'status'])\nx = 'origin/main'\n")
            self.assertEqual(scan([bad]), [bad + ":3"])
            self.assertEqual(scan([sneaky]), [sneaky + ":2"])
            self.assertEqual(scan([good]), [])

    def test_an_allow_listed_name_is_not_flagged_a_new_file_with_the_same_call_is(self):
        call = "import subprocess\nsubprocess.run(['git', 'diff', '--name-only', 'origin/main'])\n"
        with tempfile.TemporaryDirectory() as d:
            old = os.path.join(d, "test_defect_2233.py")
            new = os.path.join(d, "test_defect_9999.py")
            for f in (old, new):
                Path(f).write_text(call)
            self.assertEqual(scan([old]), [old + ":2"])
            self.assertEqual(flagged([old, new]), [new + ":2"])
            self.assertEqual(flagged([old, new], allowed={}), [old + ":2", new + ":2"])

    def test_the_allow_list_holds_exactly_these_three_files_and_each_still_has_the_call(self):
        self.assertEqual(sorted(ALLOWED), ["test_defect_2233.py", "test_defect_2236.py", "test_g11_sweep_tick.py"])
        for name, reason in ALLOWED.items():
            self.assertTrue(reason, name)
            p = Path(__file__).resolve().parent / name
            self.assertTrue(p.is_file(), "%s is gone: remove its allow-list line" % name)
            self.assertTrue(scan([p]), "%s no longer runs such a diff: remove its allow-list line" % name)


if __name__ == "__main__":
    unittest.main()
