"""W5-5j: guards of tools/qa_server/qa_run.sh not pinned by W5-5c to W5-5i, offline on fixture repos (--repo/--head/--base form, no network, no gh).
J1 npm ci that fails = NOT_CHECKED npm_ci (rc 2), and npm is not called when node_modules exists or there is no package-lock.json;
J2 a failure beats a not-checked step: QA_FAILED (rc 1) and the not-checked step is not named; J3 two failing checks are both named, in the order test_honesty then tests:<m>;
J4 verdict.txt in the facts folder equals the printed line for NOT_CHECKED and QA_FAILED too (not only PASS).
QA_RUN_SCRIPT_UNDER_TEST points the tests at a broken copy (red-first checks only)."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.environ.get("QA_RUN_SCRIPT_UNDER_TEST") or os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
PASSING = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"
FAILING = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 2)\n"
EXIT0 = "import sys\nsys.exit(0)\n"
EXIT1 = "import sys\nsys.exit(1)\n"
EXIT2 = "import sys\nsys.exit(2)\n"
GATE_PLAIN = '#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n'
GATE_75 = "#!/bin/bash\nexit 75\n"
LOCK = '{"lockfileVersion": 3}\n'


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class QaRunGuards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        self.npm_log = os.path.join(self.tmp.name, "npm_calls.txt")

    def fake_npm(self, rc):
        p = os.path.join(self.bin, "npm")
        with open(p, "w") as fh:
            fh.write('#!/bin/bash\necho "$@" >> %s\nexit %d\n' % (self.npm_log, rc))
        os.chmod(p, 0o755)

    def npm_calls(self):
        if not os.path.exists(self.npm_log):
            return []
        with open(self.npm_log) as fh:
            return fh.read().splitlines()

    def fixture(self, base_files, head_files):
        self.n += 1
        repo = os.path.join(self.tmp.name, "clone%d" % self.n)
        os.makedirs(repo)
        git(repo, "init", "-q")
        shas = []
        for files in (base_files, head_files):
            for name, text in files.items():
                p = os.path.join(repo, name)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "w") as fh:
                    fh.write(text)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", "c")
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def run_qa(self, repo, base, head, gate=GATE_PLAIN, honesty=EXIT0):
        gp = os.path.join(self.tmp.name, "gate.sh")
        with open(gp, "w") as fh:
            fh.write(gate)
        hp = os.path.join(self.tmp.name, "honesty_override.py")
        with open(hp, "w") as fh:
            fh.write(honesty)
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=gp, HONESTY=hp, PATH=self.bin + os.pathsep + os.environ["PATH"])
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()

    def verdict_file(self, head):
        with open(os.path.join(self.tmp.name, "runs", "facts", "local-" + head[:8], "verdict.txt")) as fh:
            return fh.read().strip()

    def simple(self, head_tests=PASSING, extra=None):
        base = {"engine/tests/test_a.py": PASSING + "\n"}
        head = {"engine/tests/test_a.py": head_tests}
        head.update(extra or {})
        return self.fixture(base, head)

    def test_j1_failing_npm_ci_is_not_checked(self):
        self.fake_npm(1)
        repo, base, head = self.simple(extra={"engine/xstate/package-lock.json": LOCK})
        rc, out = self.run_qa(repo, base, head)
        self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED npm_ci" % head[:8]))
        self.assertEqual(self.npm_calls(), [])
        self.assertFalse(any(c.startswith("ci ") for c in self.npm_calls()), self.npm_calls())

    def test_j1b_npm_not_called_with_node_modules_or_without_lock(self):
        self.fake_npm(1)
        repo, base, head = self.simple(extra={"engine/xstate/package-lock.json": LOCK})
        os.makedirs(os.path.join(repo, "engine", "xstate", "node_modules"))
        rc, out = self.run_qa(repo, base, head)
        self.assertEqual(rc, 0, out)
        repo, base, head = self.simple()
        rc, out = self.run_qa(repo, base, head)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.npm_calls(), [])

    def test_j2_a_failure_beats_a_not_checked_step(self):
        repo, base, head = self.simple()
        rc, out = self.run_qa(repo, base, head, gate=GATE_75, honesty=EXIT1)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED test_honesty" % head[:8]))

    def test_j3_two_failing_checks_are_both_named_in_order(self):
        repo, base, head = self.simple(head_tests=FAILING)
        rc, out = self.run_qa(repo, base, head, honesty=EXIT1)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED test_honesty tests:test_a" % head[:8]))

    def test_j4_verdict_file_equals_the_line_for_every_verdict(self):
        repo, base, head = self.simple(head_tests=FAILING)
        rc, out = self.run_qa(repo, base, head)
        self.assertEqual((rc, self.verdict_file(head)), (1, out))
        repo, base, head = self.simple(head_tests=PASSING + "\n\n")
        rc, out = self.run_qa(repo, base, head, honesty=EXIT2)
        self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED test_honesty" % head[:8]))
        self.assertEqual(self.verdict_file(head), out)


if __name__ == "__main__":
    unittest.main()
