"""Row 1974 (V1 gap P-pickup-path): pickup_path reports, per build lead, the count in Build, the target 10 and the shortfall. Pure report lines; fakes only, no KV, no ledger, no GitHub."""
import ast
import builtins
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import pathlib
from unittest import mock

from bifrost import pickup_path as pp

HERE = pathlib.Path(__file__).resolve()
REPO = HERE.parents[2]


class Path(unittest.TestCase):
    def test_one_line_per_lead_with_count_and_ten(self):
        lines = pp.per_lead_lines({"Cap": 10, "Banner": 7, "Stark": 0})
        self.assertEqual(lines, ["Cap: 10 of 10 in Build, short by 0",
                                 "Banner: 7 of 10 in Build, short by 3",
                                 "Stark: 0 of 10 in Build, short by 10"])
        self.assertEqual(pp.BUILD_LEADS, ("Cap", "Banner", "Stark"))
        self.assertEqual(pp.PER_LEAD_BUILD_TARGET, 10)
        # a lead outside the three is not reported
        self.assertEqual(len(pp.per_lead_lines({"Cap": 1, "Banner": 1, "Stark": 1, "Parker": 4})), 3)

    def test_shortfall_is_ten_minus_count_never_negative(self):
        for have in range(0, 25):
            line = pp.per_lead_lines({"Cap": have, "Banner": 10, "Stark": 10})[0]
            self.assertEqual(line, "Cap: %d of 10 in Build, short by %d" % (have, max(0, 10 - have)))
        self.assertTrue(pp.per_lead_lines({"Cap": 12, "Banner": 10, "Stark": 10})[0].endswith("short by 0"))
        self.assertEqual(pp.shortfall(0), 10)
        self.assertEqual(pp.shortfall(10), 0)
        self.assertEqual(pp.shortfall(15), 0)

    def test_an_unread_lead_is_not_checked(self):
        for bad in (None, "7", 7.0, True, -1, [], {}):
            lines = pp.per_lead_lines({"Cap": bad, "Banner": 4, "Stark": 10})
            self.assertEqual(lines[0], "Cap: not checked: the Build count of this lead was not read")
            self.assertNotIn("short by", lines[0])
            self.assertEqual(lines[1], "Banner: 4 of 10 in Build, short by 6")
        # a lead missing from the state, and a state that is not a dict
        self.assertEqual(pp.per_lead_lines({"Cap": 3, "Banner": 3})[2], "Stark: not checked: the Build count of this lead was not read")
        out = pp.per_lead_lines(None)
        self.assertEqual(len(out), 3)
        self.assertEqual([l for l in out if "short by" in l], [])
        self.assertEqual(pp.shortfall(None), None)

    def test_the_report_is_pure(self):
        def boom(*a, **k):
            raise AssertionError("I/O or clock read inside the report")
        state = {"Cap": 2, "Banner": 10, "Stark": 11}
        before = dict(state)
        with mock.patch.object(builtins, "open", boom), mock.patch.object(time, "time", boom), \
                mock.patch.object(time, "monotonic", boom), mock.patch.object(os, "system", boom), \
                mock.patch.object(subprocess, "run", boom), mock.patch.object(subprocess, "Popen", boom):
            a = pp.per_lead_lines(state)
            b = pp.per_lead_lines(state)
        self.assertEqual(a, b)
        self.assertEqual(state, before)
        tree = ast.parse(pickup_path_src())
        mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        mods |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(mods & {"time", "datetime", "os", "subprocess", "socket", "urllib", "http", "requests", "sys", "pathlib", "shutil"}, set())

    def test_honesty_check_passes_on_the_branch(self):
        # origin/main is not in every checkout: build a one-commit-apart repo with this file added and run the real honesty_check on it; then read this file for skips
        tmp = tempfile.mkdtemp(prefix="honesty-1974-")
        try:
            def git(*a):
                return subprocess.run(["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(a), capture_output=True, text=True, check=True)
            git("init", "-q")
            os.makedirs(os.path.join(tmp, "engine", "tests"))
            pathlib.Path(tmp, "engine", "tests", "test_old.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n")
            git("add", "-A")
            git("commit", "-q", "-m", "base")
            base = git("rev-parse", "HEAD").stdout.strip()
            shutil.copy(str(HERE), os.path.join(tmp, "engine", "tests", HERE.name))
            git("add", "-A")
            git("commit", "-q", "-m", "head")
            r = subprocess.run([sys.executable, str(REPO / "tools" / "honesty_check.py"), "--base", base, "--head", "HEAD", "--repo", tmp], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        src = HERE.read_text()
        for word in ("skip", "xfail", "expectedFailure"):
            self.assertNotIn("." + word, src.replace('"."', ""))


def pickup_path_src():
    return (REPO / "engine" / "bifrost" / "pickup_path.py").read_text()


if __name__ == "__main__":
    unittest.main()
