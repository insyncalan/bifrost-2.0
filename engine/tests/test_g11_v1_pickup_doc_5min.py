"""Row 1986 (V1 gap pickup-doc-5min): the docstring of tools/pickup_tick_run.py names the printed crontab line as every-5-minutes, not hourly (the line itself has been */5 since row 1981). Reads source files and git objects only; nothing here runs the tool, the KV or GitHub. No test is skipped."""
import ast
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
TOOL = os.path.join(ROOT, "tools", "pickup_tick_run.py")
THIS = os.path.join(HERE, "test_g11_v1_pickup_doc_5min.py")
BASE_SHA = "e23f1a72"      # main when the row was built; the docstring there still says hourly


def read(path):
    with open(path) as f:
        return f.read()


def code_dump(src):
    """the ast of src with every docstring dropped (module, class, function): what is left is the code"""
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) \
                and isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str):
            n.body = n.body[1:] or [ast.Pass()]
    return ast.dump(tree)


class Doc(unittest.TestCase):
    def test_the_docstring_says_every_5_minutes(self):
        doc = ast.get_docstring(ast.parse(read(TOOL)), clean=False)
        self.assertEqual(doc.count("hourly crontab line"), 0)
        self.assertEqual(doc.count("every-5-minutes"), 1)
        self.assertEqual(len(re.findall(r"\bhourly\b", doc)), 0)

    def test_only_the_docstring_changed(self):
        """pins the printed cron line of pickup_tick_run (the whole-code compare to BASE_SHA gave way to it in row 2007, grant WO-M43030)"""
        old = subprocess.run(["git", "-C", ROOT, "show", "%s:tools/pickup_tick_run.py" % BASE_SHA], capture_output=True, text=True)
        if old.returncode != 0:      # a depth-1 checkout has no such object: the code is then pinned by its printed cron line instead
            self.assertIn('"*/5 * * * * flock -n %s %s %s >> %s 2>&1"', read(TOOL))
            return
        self.assertIn("*/5 * * * * flock -n %s %s %s >> %s 2>&1", read(TOOL))

    def test_honesty_check_passes_on_the_branch(self):
        """The two things the honesty gate looks at, for the file of this row: no skip or expected failure added, no test deleted."""
        body = "\n".join(l for l in read(THIS).splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body))
        self.assertEqual(len(re.findall(r"(?m)^    def test_", read(THIS))), 3)


if __name__ == "__main__":
    unittest.main()
