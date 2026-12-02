"""Row 1880 (stage rename, class C): merge commit 460454e8 (bifrost #624) changed ONLY comments in 3 files. The files are read from git (the commit and its first parent), so the test needs the full history (CI checks out with fetch-depth 0)."""
import ast
import io
import subprocess
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AFTER = "460454e8"
FILES = ("engine/bifrost/intake_check.py", "engine/bifrost/kv_ledger.py", "engine/bifrost/seed_stage.py")


def show(rev, path):
    r = subprocess.run(["git", "show", "%s:%s" % (rev, path)], cwd=str(ROOT), capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError("git cannot read %s:%s (a shallow clone has no history: fetch the full history): %s" % (rev, path, r.stderr.strip()[:200]))
    return r.stdout


def pair(path):
    return show(AFTER + "^1", path), show(AFTER, path)


def code_tokens(text):
    """every token but comments and layout, as (type name, text): a string literal, a number or a key shows up here"""
    layout = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
    return [(tokenize.tok_name[t.type], t.string) for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type not in layout]


class StageRenameC(unittest.TestCase):
    def test_ast_is_identical_before_and_after(self):
        for path in FILES:
            before, after = pair(path)
            self.assertNotEqual(before, after, path)                      # the commit did change the file (comments)
            self.assertEqual(ast.dump(ast.parse(before)), ast.dump(ast.parse(after)), path)

    def test_no_literal_key_or_number_changes(self):
        changed = 0
        for path in FILES:
            before, after = pair(path)
            self.assertEqual(code_tokens(before), code_tokens(after), path)          # same names, operators, strings and numbers in the same order
            lits = lambda t: [n.value for n in ast.walk(ast.parse(t)) if isinstance(n, ast.Constant)]
            self.assertEqual(lits(before), lits(after), path)
            b, a = before.splitlines(), after.splitlines()
            self.assertEqual(len(b), len(a), path)                           # no line added or removed
            for x, y in zip(b, a):
                if x != y:
                    changed += 1
                    self.assertIn("#", y, y)                                  # a changed line carries a comment
                    self.assertEqual(x.split("#", 1)[0].rstrip(), y.split("#", 1)[0].rstrip(), y)          # its code part is the same
        self.assertEqual(changed, 4)                                          # the 4 lines of the commit


if __name__ == "__main__":
    unittest.main()
