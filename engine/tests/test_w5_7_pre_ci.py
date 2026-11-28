"""W5-7: the local pre-CI on a fixture repo. D1 six steps and the head sha recorded; D2 a line 3.9 cannot parse fails; D3 a deleted test, an added skip, fewer asserts each fail alone; D4 only named and affected tests run."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PRE = os.path.join(REPO, "tools", "pre_ci.py")
ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
FOO_T = "import unittest\nfrom bifrost import foo\n\n\nclass Foo(unittest.TestCase):\n    def test_old(self):\n        self.assertEqual(foo.one(), 1)\n        self.assertTrue(True)\n\n    def test_keep(self):\n        self.assertEqual(foo.one(), 1)\n"
OTHER_T = "import unittest\n\n\nclass Other(unittest.TestCase):\n    def test_other(self):\n        open('RAN_OTHER', 'w').close()\n        self.assertTrue(True)\n"


class PreCI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.repo = os.path.join(cls.tmp, "clone")
        os.makedirs(os.path.join(cls.repo, "engine", "tests"))
        for d in ("bifrost", "migrations"):
            shutil.copytree(os.path.join(REPO, "engine", d), os.path.join(cls.repo, "engine", d), ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(os.path.join(REPO, "rules"), os.path.join(cls.repo, "rules"))
        os.makedirs(os.path.join(cls.repo, "engine", "xstate"))
        for f in ("decide.mjs", "transitions.mjs", "routes.mjs", "package.json", "package-lock.json"):
            shutil.copy(os.path.join(REPO, "engine", "xstate", f), os.path.join(cls.repo, "engine", "xstate", f))
        shutil.copy(os.path.join(REPO, ".nvmrc"), cls.repo)
        os.symlink(os.path.realpath(os.path.join(REPO, "engine", "xstate", "node_modules")), os.path.join(cls.repo, "engine", "xstate", "node_modules"))
        open(os.path.join(cls.repo, ".gitignore"), "w").write("node_modules\n__pycache__\nRAN_OTHER\n")
        open(os.path.join(cls.repo, "engine", "bifrost", "foo.py"), "w").write("def one():\n    return 1\n")
        open(os.path.join(cls.repo, "engine", "tests", "test_foo.py"), "w").write(FOO_T)
        open(os.path.join(cls.repo, "engine", "tests", "test_other.py"), "w").write(OTHER_T)
        cls.git("init", "-q", "-b", "main")
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", "base")
        cls.base = cls.git("rev-parse", "HEAD")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def git(cls, *a):
        return subprocess.run(["git", "-C", cls.repo, *a], check=True, capture_output=True, text=True, env=ENV).stdout.strip()

    def head(self, edits, named=("tests/test_foo.py::test_new",), name="x"):
        """a branch off the base with `edits` {path: text|None} committed; -> (facts path, head sha)"""
        self.git("checkout", "-q", "-B", name, self.base)
        for p, text in edits.items():
            f = os.path.join(self.repo, p)
            if text is None:
                os.remove(f)
            else:
                os.makedirs(os.path.dirname(f), exist_ok=True)
                open(f, "w").write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        h = self.git("rev-parse", "HEAD")
        fp = os.path.join(self.tmp, name + ".json")
        json.dump({"head": h, "base_sha": self.base, "named_tests": list(named)}, open(fp, "w"))
        return fp, h

    def run_pre(self, facts, *extra, env=None):
        p = subprocess.run([sys.executable, PRE, facts, "--repo", self.repo, "--no-gate", *extra], capture_output=True, text=True, env=env or os.environ)
        return p.returncode, self.parse(p.stdout), p.stderr

    @staticmethod
    def parse(stdout):
        js = [ln for ln in stdout.splitlines() if ln.startswith("{")]
        return json.loads(js[-1]) if js else None

    GOOD = {"engine/bifrost/foo.py": "def one():\n    return 1\n\n\ndef two():\n    return 2\n",
            "engine/tests/test_foo.py": FOO_T + "\n    def test_new(self):\n        self.assertEqual(foo.two(), 2)\n"}

    def test_d1_a_good_change_runs_the_six_steps_and_records_the_head_sha(self):
        f, h = self.head(self.GOOD, name="good")
        rc, out, err = self.run_pre(f)
        self.assertEqual((rc, out["result"], out["head"], sorted(out["steps"])), (0, "pass", h, ["affected", "honesty", "named", "py39", "scan", "smoke"]), (out, err))
        self.assertTrue(all(v["result"] == "pass" for v in out["steps"].values()))

    def test_d2_a_line_python_3_9_cannot_parse_fails_the_compile_step(self):
        edits = dict(self.GOOD, **{"engine/bifrost/foo.py": self.GOOD["engine/bifrost/foo.py"] + "\n\ndef m(x):\n    match x:\n        case 1:\n            return 1\n"})
        f, _ = self.head(edits, name="py39")
        rc, out, _ = self.run_pre(f)
        self.assertEqual((rc, out["steps"]["py39"]["result"]), (1, "fail"))
        self.assertTrue(all(v["result"] == "pass" for k, v in out["steps"].items() if k != "py39"), out)

    def test_a_plain_bad_python_file_is_caught_by_the_compile_step_and_exits_1(self):
        edits = dict(self.GOOD, **{"engine/bifrost/bad_file.py": "def broken(:\n    pass\n"})      # not imported by any test: only the compile step can see it
        f, _ = self.head(edits, name="badfile")
        rc, out, _ = self.run_pre(f)
        self.assertEqual((rc, out["steps"]["py39"]["result"]), (1, "fail"))
        self.assertIn("bad_file.py", out["steps"]["py39"]["why"])

    def test_d3_a_deleted_test_an_added_skip_and_fewer_asserts_each_fail_alone(self):
        cases = {"deleted": self.GOOD["engine/tests/test_foo.py"].replace("    def test_keep(self):\n        self.assertEqual(foo.one(), 1)\n", ""),
                 "skip": self.GOOD["engine/tests/test_foo.py"].replace("    def test_keep", "    @unittest.skip('x')\n    def test_keep"),
                 "asserts": self.GOOD["engine/tests/test_foo.py"].replace("        self.assertEqual(foo.one(), 1)\n        self.assertTrue(True)\n", "        pass\n")}
        for name, text in cases.items():
            f, _ = self.head(dict(self.GOOD, **{"engine/tests/test_foo.py": text}), name="h" + name)
            rc, out, err = self.run_pre(f)
            self.assertEqual((name, rc, out["steps"]["honesty"]["result"]), (name, 1, "fail"), (out, err))
            self.assertEqual([k for k, v in out["steps"].items() if v["result"] == "fail"], ["honesty"], out)

    def test_d4_only_the_named_and_the_affected_tests_run_not_the_others(self):
        f, _ = self.head(self.GOOD, name="only")
        rc, out, _ = self.run_pre(f)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(os.path.join(self.repo, "engine", "RAN_OTHER")))      # test_other.py is neither named nor affected

    def test_a_secret_in_the_change_fails_the_scan_and_a_named_test_that_does_not_exist_fails_named(self):
        f, _ = self.head(dict(self.GOOD, **{"engine/bifrost/key.txt": "ghp_" + "a" * 30 + "\n"}), name="secret")
        rc, out, _ = self.run_pre(f)
        self.assertEqual((rc, out["steps"]["scan"]["result"]), (1, "fail"))
        self.assertNotIn("ghp_", json.dumps(out))      # never the matched text
        f, _ = self.head(self.GOOD, named=("tests/test_foo.py::test_nope",), name="nope")
        self.assertEqual(self.run_pre(f)[1]["steps"]["named"]["result"], "fail")

    def test_no_named_tests_or_bad_facts_are_not_checked_never_a_pass(self):
        f, _ = self.head(self.GOOD, named=(), name="none")
        rc, out, _ = self.run_pre(f)
        self.assertEqual((rc, out["steps"]["named"]["result"], out["result"]), (2, "not_checked", "not_checked"))
        bad = os.path.join(self.tmp, "bad.json")
        json.dump({"head": "abc", "base_sha": self.base}, open(bad, "w"))
        self.assertEqual(self.run_pre(bad)[0], 2)

    def test_a_crash_inside_pre_ci_exits_2_never_1_and_a_failed_step_prints_fail_lines_last(self):
        f, h = self.head(self.GOOD, name="crash")
        bad = os.path.join(self.tmp, "crash.json")
        json.dump({"head": h, "base_sha": self.base, "named_tests": 5}, open(bad, "w"))      # a number where a list belongs: a TypeError inside
        p = subprocess.run([sys.executable, PRE, bad, "--repo", self.repo, "--no-gate"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertNotIn("FAIL", p.stdout)
        f, _ = self.head(dict(self.GOOD, **{"engine/bifrost/key.txt": "ghp_" + "a" * 30 + "\n"}), name="failline")
        p = subprocess.run([sys.executable, PRE, f, "--repo", self.repo, "--no-gate"], capture_output=True, text=True)
        lines = p.stdout.splitlines()
        self.assertEqual((p.returncode, lines[-1]), (1, "FAIL scan"))
        self.assertTrue(lines[0].startswith("scan fail"))      # each result line is printed as it lands

    def test_a_clone_without_node_modules_is_not_checked_on_smoke_never_a_fail(self):
        f, _ = self.head(self.GOOD, name="nonode")
        link = os.path.join(self.repo, "engine", "xstate", "node_modules")
        target = os.readlink(link)
        os.remove(link)
        try:
            p = subprocess.run([sys.executable, PRE, f, "--repo", self.repo, "--no-gate"], capture_output=True, text=True)
        finally:
            os.symlink(target, link)
        self.assertEqual(p.returncode, 2, p.stdout)
        out = self.parse(p.stdout)
        self.assertEqual((out["steps"]["smoke"]["result"], out["steps"]["smoke"]["why"]), ("not_checked", "xstate not installed: run npm ci in engine/xstate"))
        self.assertNotIn("FAIL", p.stdout)

    def test_a_busy_box_does_not_start_the_tests_and_that_is_not_checked(self):
        f, _ = self.head(self.GOOD, name="busy")
        la = os.path.join(self.tmp, "loadavg")
        open(la, "w").write("999 999 999 1/1 1\n")
        env = dict(os.environ, LOADGATE_LOADAVG=la, LOADGATE_LOG=os.path.join(self.tmp, "lg.log"), LOADGATE_SLEEP="0", PRE_CI_WAIT="1")
        p = subprocess.run([sys.executable, PRE, f, "--repo", self.repo, "--gate", os.path.join(REPO, "tools", "qa_server", "loadgate.sh")], capture_output=True, text=True, env=env, timeout=900)
        out = self.parse(p.stdout)
        self.assertEqual((p.returncode, out["steps"]["named"]["result"]), (2, "not_checked"), p.stdout)


if __name__ == "__main__":
    unittest.main()
