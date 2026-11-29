"""W5-5d: gaps in the W5-5c tests of tools/qa_server/qa_run.sh, offline on fixture repos (--repo/--head/--base form, no network, no gh).
D1 pre-CI pass (base has tools/pre_ci.py, exit 0) and pre-CI fail (exit 1, FAIL lines) and pre-CI exit 2; D2 a changed module whose test fails = QA_FAILED tests:<m>;
D3 the load gate gets -p 70; D4 the honesty checker comes from the BASE, never the PR head; D5 no checker at the base = NOT_CHECKED; D6 checker exit 2 = NOT_CHECKED test_honesty;
D7 gate rc 75 = NOT_CHECKED tests:<m>; D8 no changed module = 'none changed', two changed modules both run.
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
EXIT1 = "import sys\nsys.exit(1)\n"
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

    # D1 pre-CI
    def test_d1_pre_ci_pass(self):
        repo, base, head = self.simple({"tools/pre_ci.py": PRE_PASS})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual(rc, 0, out)
        self.assertIn("pre-CI pass", out)
        self.assertNotIn("pre-CI NOT RUN", out)
        self.assertEqual(self.facts(head, "pre_ci.out").strip(), "six steps ok")
        self.assertIn(base, self.facts(head, "pre_ci_facts.json"))
        self.assertIn(head, self.facts(head, "pre_ci_facts.json"))

    def test_d1_pre_ci_fail(self):
        repo, base, head = self.simple({"tools/pre_ci.py": PRE_FAIL})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED pre_ci:smoke,py39" % head[:8])

    def test_d1_pre_ci_exit_2_is_not_checked(self):
        repo, base, head = self.simple({"tools/pre_ci.py": PRE_ERR})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED pre_ci" % head[:8])

    def test_d1_pre_ci_comes_from_the_base_not_the_head(self):
        repo, base, head = self.simple({"tools/pre_ci.py": PRE_FAIL}, {"tools/pre_ci.py": PRE_PASS})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED pre_ci:smoke,py39" % head[:8]))

    # D2 failing changed module
    def test_d2_failing_changed_module_is_qa_failed(self):
        repo, base, head = self.simple(head_tests=FAILING)
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED tests:test_a" % head[:8])
        self.assertIn("FAILED", self.facts(head, "test_a.log"))

    # D3 -p 70
    def test_d3_gate_is_called_with_p_70(self):
        gate = self.gate()
        repo, base, head = self.simple()
        rc, out, _ = self.run_qa(repo, base, head, gate=gate)
        self.assertEqual(rc, 0, out)
        with open(gate + ".argv") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("-p 70 env PYTHONPATH=. python3 -m unittest discover"), lines[0])
        self.assertIn("-p test_a.py", lines[0])

    # D4 checker from the base
    def test_d4_base_checker_fails_head_checker_passes(self):
        repo, base, head = self.simple({"tools/honesty_check.py": EXIT1}, {"tools/honesty_check.py": EXIT0})
        rc, out, _ = self.run_qa(repo, base, head, honesty=None)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED test_honesty" % head[:8]))

    def test_d4_base_checker_passes_head_checker_fails(self):
        repo, base, head = self.simple({"tools/honesty_check.py": EXIT0}, {"tools/honesty_check.py": EXIT1})
        rc, out, _ = self.run_qa(repo, base, head, honesty=None)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("QA local %s PASS honesty ok" % head[:8]), out)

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
    def test_d8_no_changed_module_says_none_changed(self):
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"README.txt": "x\n"})
        gate = self.gate()
        rc, out, _ = self.run_qa(repo, base, head, gate=gate)
        self.assertEqual(rc, 0, out)
        self.assertIn("tests: none changed ok", out)
        self.assertFalse(os.path.exists(gate + ".argv"))

    def test_d8_two_changed_modules_both_run(self):
        gate = self.gate()
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": PASSING + "\n", "engine/tests/test_b.py": PASSING})
        rc, out, _ = self.run_qa(repo, base, head, gate=gate)
        self.assertEqual(rc, 0, out)
        self.assertIn("tests: test_a\ntest_b ok", out)     # the script prints the module list one per line
        with open(gate + ".argv") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(any("-p test_a.py" in l for l in lines) and any("-p test_b.py" in l for l in lines), lines)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp.name, "runs", "facts", "local-" + head[:8], "test_b.log")))

    def test_d8_two_changed_modules_one_failing(self):
        repo, base, head = self.fixture({"engine/tests/test_a.py": PASSING}, {"engine/tests/test_a.py": PASSING + "\n", "engine/tests/test_b.py": FAILING})
        rc, out, _ = self.run_qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED tests:test_b" % head[:8]))


if __name__ == "__main__":
    unittest.main()
