"""W5-5d: more tests for tools/qa_server/qa_run.sh on top of W5-5c (C1-C7), offline on fixture repos (--repo/--head/--base form, no network, no gh).
D1 pre-CI exit 2 = NOT_CHECKED pre_ci, and pre_ci.py is taken from the BASE not the head; D5 no checker at the base = NOT_CHECKED (exact line); D6 checker exit 2 = NOT_CHECKED test_honesty;
D7 load gate rc 75 = NOT_CHECKED tests:<m>; D8 no changed module = 'none changed', two changed modules both run, one of two failing = QA_FAILED tests:<m>.
Every asserted string is the one qa_run.sh prints. QA_RUN_SCRIPT_UNDER_TEST points the tests at a broken copy (red-first checks only)."""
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
EXIT2 = "import sys\nsys.exit(2)\n"
PRE_PASS = "import sys\nprint('six steps ok')\nsys.exit(0)\n"
PRE_FAIL = "import sys\nprint('FAIL smoke')\nprint('FAIL py39')\nsys.exit(1)\n"
PRE_ERR = "import sys\nprint('Traceback')\nsys.exit(2)\n"
GATE_PLAIN = '#!/bin/bash\necho "$@" >> "$0.argv"\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n'
GATE_75 = '#!/bin/bash\necho "$@" >> "$0.argv"\nexit 75\n'


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class QaRunGaps(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0

    def gate(self, text=GATE_PLAIN):
        path = os.path.join(self.tmp.name, "gate.sh")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def fixture(self, base_files, head_files):
        """A clone with a base commit and a head commit on top; returns (repo, base, head)."""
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
            git(repo, "commit", "-q", "-m", "c%d" % len(shas))
            shas.append(git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def run_qa(self, repo, base, head, gate=None, honesty=EXIT0):
        """honesty=None: no HONESTY override, the script takes the checker from the base."""
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=gate or self.gate())
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM", "HONESTY"):
            env.pop(k, None)
        if honesty is not None:
            hp = os.path.join(self.tmp.name, "honesty_override.py")
            with open(hp, "w") as fh:
                fh.write(honesty)
            env["HONESTY"] = hp
        r = subprocess.run(["bash", SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip(), r.stderr

    def facts(self, head, name):
        with open(os.path.join(self.tmp.name, "runs", "facts", "local-" + head[:8], name)) as fh:
            return fh.read()

    def simple(self, base_extra=None, head_files=None, base_tests=PASSING, head_tests=PASSING):
        base = {"engine/tests/test_a.py": base_tests + "\n"}
        base.update(base_extra or {})
        head = {"engine/tests/test_a.py": head_tests}
        head.update(head_files or {})
        return self.fixture(base, head)

    def test_d1_pre_ci_exit_2_is_not_checked(self):
        repo, base, head = self.simple({"tools/pre_ci.py": PRE_ERR})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED pre_ci" % head[:8])

    def test_d1_pre_ci_comes_from_the_base_not_the_head(self):
        repo, base, head = self.simple({"tools/pre_ci.py": PRE_FAIL}, {"tools/pre_ci.py": PRE_PASS})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED pre_ci:smoke,py39" % head[:8]))

    # D5 no checker at the base
    def test_d5_no_checker_at_the_base(self):
        repo, base, head = self.simple(None, {"tools/honesty_check.py": EXIT0})
        rc, out, _ = self.run_qa(repo, base, head, honesty=None)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED no tools/honesty_check.py at the base (W5-6 not on main: set HONESTY=path)" % head[:8])

    # D6 checker exit 2
    def test_d6_checker_exit_2_is_not_checked(self):
        repo, base, head = self.simple()
        rc, out, _ = self.run_qa(repo, base, head, honesty=EXIT2)
        self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED test_honesty" % head[:8]))

    # D7 gate rc 75
    def test_d7_gate_75_is_not_checked(self):
        repo, base, head = self.simple()
        rc, out, _ = self.run_qa(repo, base, head, gate=self.gate(GATE_75))
        self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED tests:test_a" % head[:8]))

    # D8 changed module counts
    def test_d8_no_changed_module_says_none_changed(self):      # W5-5h: the name is kept (honesty_check reads a renamed test as a deleted one); it used to expect 'tests: none changed ok' and a PASS, it now expects NOT_CHECKED, rc 2: a head with no changed test gives the QA nothing to run
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"README.txt": "x\n"})
        gate = self.gate()
        rc, out, _ = self.run_qa(repo, base, head, gate=gate)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED no changed tests (nothing to run: a change with no test is not QA-passed)" % head[:8])
        self.assertFalse(os.path.exists(gate + ".argv"))

    def test_d8_two_changed_modules_both_run(self):
        gate = self.gate()
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": PASSING + "\n", "engine/tests/test_b.py": PASSING})
        rc, out, _ = self.run_qa(repo, base, head, gate=gate)
        self.assertEqual(rc, 0, out)
        self.assertIn("tests: test_a, test_b ok", out)     # the module list stays on the one verdict line
        self.assertEqual(len(out.splitlines()), 1, out)
        with open(gate + ".argv") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(any("-p test_a.py" in l for l in lines) and any("-p test_b.py" in l for l in lines), lines)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp.name, "runs", "facts", "local-" + head[:8], "test_b.log")))

    def test_d8_verdict_is_one_line_and_in_verdict_file(self):
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": PASSING + "\n", "engine/tests/test_b.py": PASSING, "engine/tests/test_c.py": PASSING})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out, "QA local %s PASS honesty ok; tests: test_a, test_b, test_c ok; pre-CI NOT RUN; CI not run (local); scope/read/by-eye NOT RUN here" % head[:8])
        with open(os.path.join(self.tmp.name, "runs", "facts", "local-" + head[:8], "verdict.txt")) as fh:
            self.assertEqual(len(fh.read().splitlines()), 1)

    def test_d8_two_changed_modules_one_failing(self):
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": PASSING + "\n", "engine/tests/test_b.py": FAILING})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED tests:test_b" % head[:8]))


if __name__ == "__main__":
    unittest.main()
