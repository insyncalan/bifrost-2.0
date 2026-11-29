"""W5-5c: tools/qa_server/qa_run.sh run offline on a tiny fixture repo (--repo/--head/--base form, no network, no gh).
C1 a changed passing test module = PASS, exit 0, result line in $FACTS; C2 a change that deletes a test = QA_FAILED test_honesty, exit 1 (regression);
C3 a missing argument and an unknown sha = exit 2, never a pass."""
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

    def run_qa(self, *args):
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=self.gate, HONESTY=HONESTY)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", SCRIPT, *args], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip(), r.stderr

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


if __name__ == "__main__":
    unittest.main()
