"""Row 1950: the fake Kvl of test_g11_feed_intake.py closes its event loop at the end of each test.
Every check runs the old file in a subprocess and reads only exit codes, counts and warning lines.
The discover glob form also finds this file, so a nested run loads no test from it (NESTED) instead of recursing."""
import ast
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.dirname(HERE)
OLD = os.path.join(HERE, "test_g11_feed_intake.py")
NESTED = "BIFROST_LOOP_ROW_NESTED"
GLOB = "test_g11_feed_intake*.py"
WAIT = 120
LINE = "self.addCleanup(self.kvl.loop.close)"
ANCHOR = "self.kvl = Kvl(self.store)"
OLD_TESTS = 39
ALLOWED = {"-m", "unittest", "-W", "error::ResourceWarning", "tests.test_g11_feed_intake", "discover", "-s", "tests", "-t", "-p",
           GLOB, NESTED, "1", "utf-8", "\n", "", "Ran (\\d+) tests?", "unclosed event loop", "unclosed <socket", "def close(self):", "def ",
           LINE, ANCHOR, "self.closed = True", "tests", "Loop"}


def run(args, env=None):
    e = dict(os.environ)
    e[NESTED] = "1"
    return subprocess.run([sys.executable] + args, cwd=ENGINE, capture_output=True, text=True, timeout=WAIT, env=e)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite() if os.environ.get(NESTED) else tests


def count_of(res):
    m = re.search("Ran (\\d+) tests?", res.stderr)
    return int(m.group(1)) if m else None


class Loop(unittest.TestCase):
    def w_error(self):
        return run(["-W", "error::ResourceWarning", "-m", "unittest", "tests.test_g11_feed_intake"])

    def test_the_old_file_passes_under_w_error_resourcewarning(self):
        res = self.w_error()
        self.assertEqual((res.returncode, count_of(res)), (0, OLD_TESTS))

    def test_no_unclosed_loop_or_socket_line_in_the_w_error_run(self):
        res = self.w_error()
        lines = res.stderr.splitlines()
        self.assertEqual(sum("unclosed event loop" in x for x in lines), 0)
        self.assertEqual(sum("unclosed <socket" in x for x in lines), 0)

    def test_the_discover_glob_form_passes_3_of_3_runs(self):
        with mock.patch.dict(os.environ, {NESTED: "1"}):
            want = unittest.TestLoader().discover(HERE, pattern=GLOB, top_level_dir=HERE).countTestCases()
        got = [run(["-m", "unittest", "discover", "-s", "tests", "-t", "tests", "-p", GLOB]) for _ in range(3)]
        self.assertEqual([(r.returncode, count_of(r)) for r in got], [(0, want)] * 3)

    def test_the_dotted_form_still_runs_39_tests_ok(self):
        res = run(["-m", "unittest", "tests.test_g11_feed_intake"])
        self.assertEqual((res.returncode, count_of(res)), (0, OLD_TESTS))

    def test_the_old_file_gets_one_cleanup_line_and_close_keeps_its_one_line(self):
        with open(OLD, encoding="utf-8") as f:
            lines = [x.strip() for x in f.read().split("\n")]
        self.assertEqual(lines.count(LINE), 1)
        self.assertEqual(lines[lines.index(ANCHOR) + 1], LINE)
        i = lines.index("def close(self):")
        body = []
        for x in lines[i + 1:]:
            if x == "" or x.startswith("def "):
                break
            body.append(x)
        self.assertEqual(body, ["self.closed = True"])

    def test_the_new_file_asserts_only_codes_and_counts(self):
        with open(__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        cls = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Loop"][0]
        seen = set()
        for fn in cls.body:
            doc = ast.get_docstring(fn, clean=False)
            for n in ast.walk(fn):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value != doc:
                    seen.add(n.value)
        self.assertEqual(seen - ALLOWED, set())


if __name__ == "__main__":
    unittest.main()
