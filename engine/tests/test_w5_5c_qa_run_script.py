"""W5-5c: tools/qa_server/qa_run.sh run offline on a tiny fixture repo (--repo/--head/--base form, no network, no gh).
C1 a changed passing test module = PASS, exit 0, result line in $FACTS; C2 a change that deletes a test = QA_FAILED test_honesty, exit 1 (regression);
C3 a missing argument and an unknown sha = exit 2, never a pass; C4 a stub pre_ci.py at the base: exit 0 = "pre-CI pass", exit 1 = QA_FAILED pre_ci:<steps>, exit 3 = NOT_CHECKED pre_ci;
C5 a changed test module that fails = QA_FAILED tests:<module>; C6 the load gate gets "-p 70"; C7 the honesty checker is read from the BASE, never from the head."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
HONESTY = os.path.join(REPO, "tools", "honesty_check.py")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
TWO = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 2)\n"
THREE = TWO + "\n    def test_three(self):\n        self.assertEqual(3, 3)\n"
ONE = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class QaRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        t = cls.tmp.name
        cls.repo = os.path.join(t, "clone")
        os.makedirs(os.path.join(cls.repo, "engine", "tests"))
        cls.gate = os.path.join(t, "gate.sh")
        with open(cls.gate, "w") as fh:
            fh.write('#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')   # stands in for loadgate.sh: no load wait
        git(cls.repo, "init", "-q")
        cls.base = cls._commit("test_a.py", TWO, "base")
        cls.good = cls._commit("test_a.py", THREE, "adds a test")
        git(cls.repo, "checkout", "-q", cls.base)
        cls.bad = cls._commit("test_a.py", ONE, "deletes a test")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def _commit(cls, name, text, msg):
        with open(os.path.join(cls.repo, "engine", "tests", name), "w") as fh:
            fh.write(text)
        git(cls.repo, "add", "-A")
        git(cls.repo, "commit", "-q", "-m", msg)
        return git(cls.repo, "rev-parse", "HEAD")

    def run_qa(self, *args, gate=None, honesty=HONESTY):
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=gate or self.gate)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM", "HONESTY"):
            env.pop(k, None)
        if honesty:
            env["HONESTY"] = honesty
        r = subprocess.run(["bash", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip(), r.stderr

    def make_repo(self, name, base_files, head_files):
        """A throw-away repo: base commit holds base_files, head commit (on top) adds/replaces head_files. Returns (repo, base, head)."""
        repo = os.path.join(self.tmp.name, name)
        os.makedirs(repo)
        git(repo, "init", "-q")
        shas = []
        for files, msg in ((base_files, "base"), (head_files, "head")):
            for rel, text in files.items():
                path = os.path.join(repo, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write(text)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", msg)
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def test_c1_passing_change_is_pass(self):
        rc, out, _ = self.run_qa("--repo", self.repo, "--head", self.good, "--base", self.base)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("QA local %s PASS " % self.good[:8]), out)
        self.assertIn("tests: test_a ok", out)
        self.assertIn("pre-CI NOT RUN", out)
        self.assertIn("scope/read/by-eye NOT RUN here", out)
        verdict = os.path.join(self.tmp.name, "runs", "facts", "local-" + self.good[:8], "verdict.txt")
        with open(verdict) as fh:
            self.assertEqual(fh.read().strip(), out)

    def test_c2_deleted_test_is_qa_failed(self):
        rc, out, _ = self.run_qa("--repo", self.repo, "--head", self.bad, "--base", self.base)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED test_honesty" % self.bad[:8])

    def test_c3_bad_arguments_exit_2(self):
        rc, out, err = self.run_qa("--repo", self.repo)
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("usage", err)
        rc, out, _ = self.run_qa("--repo", self.repo, "--head", "nosuchref", "--base", self.base)
        self.assertEqual((rc, out), (2, "QA local NOT_CHECKED bad sha"))

    def pre_ci_repo(self, name, code, step_lines=""):
        stub = "import sys\nsys.stdout.write(%r)\nsys.exit(%d)\n" % (step_lines, code)
        return self.make_repo(name, {"engine/tests/test_a.py": TWO, "tools/pre_ci.py": stub}, {"engine/tests/test_a.py": THREE})

    def test_c4_pre_ci_pass_fail_not_checked(self):
        repo, base, head = self.pre_ci_repo("pre_ok", 0)
        rc, out, _ = self.run_qa("--repo", repo, "--head", head, "--base", base)
        self.assertEqual(rc, 0, out)
        self.assertIn("; pre-CI pass;", out)
        self.assertNotIn("pre-CI NOT RUN", out)
        repo, base, head = self.pre_ci_repo("pre_bad", 1, "FAIL step_two\nFAIL step_five\n")
        rc, out, _ = self.run_qa("--repo", repo, "--head", head, "--base", base)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED pre_ci:step_two,step_five" % head[:8])
        repo, base, head = self.pre_ci_repo("pre_err", 3)
        rc, out, _ = self.run_qa("--repo", repo, "--head", head, "--base", base)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED pre_ci" % head[:8])

    def test_c5_failing_changed_module_is_qa_failed(self):
        failing = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 3)\n"
        repo, base, head = self.make_repo("failing", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": failing})
        rc, out, _ = self.run_qa("--repo", repo, "--head", head, "--base", base)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED tests:test_a" % head[:8])

    def test_c6_load_gate_gets_p_70(self):
        argv = os.path.join(self.tmp.name, "gate_argv.txt")
        gate = os.path.join(self.tmp.name, "gate_rec.sh")
        with open(gate, "w") as fh:
            fh.write('#!/bin/bash\nprintf \'%%s\\n\' "$*" >> %s\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n' % argv)
        rc, out, _ = self.run_qa("--repo", self.repo, "--head", self.good, "--base", self.base, gate=gate)
        self.assertEqual(rc, 0, out)
        with open(argv) as fh:
            lines = fh.read().splitlines()
        self.assertTrue(lines and lines[0].startswith("-p 70 env "), lines)

    def test_c7_honesty_checker_comes_from_the_base(self):
        with open(HONESTY) as fh:
            honest = fh.read()
        liar = "import sys\nsys.exit(0)\n"
        repo, base, head = self.make_repo("liar", {"engine/tests/test_a.py": TWO, "tools/honesty_check.py": honest},
                                          {"engine/tests/test_a.py": ONE, "tools/honesty_check.py": liar})
        rc, out, _ = self.run_qa("--repo", repo, "--head", head, "--base", base, honesty=None)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED test_honesty" % head[:8])
        repo, base, head = self.make_repo("nobase", {"engine/tests/test_a.py": TWO}, {"engine/tests/test_a.py": THREE, "tools/honesty_check.py": liar})
        rc, out, _ = self.run_qa("--repo", repo, "--head", head, "--base", base, honesty=None)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT_CHECKED no tools/honesty_check.py at the base", out)


if __name__ == "__main__":
    unittest.main()
