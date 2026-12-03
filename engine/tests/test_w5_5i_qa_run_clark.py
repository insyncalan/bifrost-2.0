"""W5-5i: tools/qa_server/qa_run.sh CLARK mode, offline on a tiny fixture repo with stub dev/run_tests.py, core_select.py and ci_scan.py (and a stub gh).
K1 changed tests/test_*.py pass = PASS, exit 0, one line, mode found by itself (no engine/tests, dev/run_tests.py at the base); K2 a failing changed test = QA_FAILED tests:<file>;
K3 the load gate gets -p 80 and the runner gets the file name and --with-quarantined; K4 core_select --check exit 1 = QA_FAILED core_select; K5 ci_scan of the BASE (not the head) exit 1 = QA_FAILED ci_scan;
K6 a merge conflict with main = QA_FAILED merge_conflict; K7 no changed test = NOT_CHECKED, exit 2; K8 a deleted test = QA_FAILED test_deleted:<file>;
K9 the Tests run of the exact head: success = "ci pass", failure = QA_FAILED ci, in progress or none = NOT_CHECKED ci; K10 a gate that does not start (75) = NOT_CHECKED, never a pass;
K11 the old layout (engine/tests) is unaffected by the new code path; K12 no PASS word in a non-pass line."""
import os
import subprocess
import tempfile
import unittest

import test_w5_5c_qa_run_script as c

RUN_TESTS = '''import subprocess, sys
a = [x for x in sys.argv[1:] if not x.startswith("--")]
open("../gate_args.log", "a").write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(subprocess.call([sys.executable, "-m", "unittest", a[0][:-3]], cwd="tests"))
'''
CORE = 'import os, sys\nsys.exit(1 if os.path.exists("CORE_BAD") else 0)\n'
SCAN = 'import subprocess, sys\na = sys.argv\nr, b, h = a[a.index("--repo") + 1], a[a.index("--base") + 1], a[a.index("--head") + 1]\nn = subprocess.run(["git", "diff", "--name-only", b, h], cwd=r, capture_output=True, text=True).stdout\nsys.exit(1 if "secret.txt" in n else 0)\n'
GH = '#!/bin/bash\n[ -n "$FAKE_RUN" ] && echo "$FAKE_RUN" || echo none\n'
BASE_FILES = {"dev/run_tests.py": RUN_TESTS, "dev/tools/core_select.py": CORE, "dev/tools/ci_scan.py": SCAN, "tests/test_a.py": c.TWO, "src/m.txt": "one\n"}


class Clark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.gate = os.path.join(cls.tmp.name, "gate.sh")
        with open(cls.gate, "w") as fh:
            fh.write('#!/bin/bash\necho "$@" >> "$GATE_LOG"\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')
        cls.gh = os.path.join(cls.tmp.name, "gh")
        with open(cls.gh, "w") as fh:
            fh.write(GH)
        os.chmod(cls.gh, 0o755)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def repo(self, name, head_files, base_files=None, delete=()):
        repo = os.path.join(self.tmp.name, name)
        os.makedirs(repo)
        c.git(repo, "init", "-q")
        shas = []
        for files, msg in ((BASE_FILES if base_files is None else base_files, "base"), (head_files, "head")):
            for rel, text in files.items():
                path = os.path.join(repo, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write(text)
            if msg == "head":
                for rel in delete:
                    c.git(repo, "rm", "-q", rel)
            c.git(repo, "add", "-A")
            c.git(repo, "commit", "-q", "-m", msg, "--allow-empty")
            shas.append(c.git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def qa(self, repo, base, head, run=None, gate=None, extra=()):
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=gate or self.gate, GATE_LOG=os.path.join(repo, "..", "gate_" + os.path.basename(repo) + ".log"))
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM", "QA_GH", "FAKE_RUN"):
            env.pop(k, None)
        if run is not None:
            env.update(QA_GH=self.gh, FAKE_RUN=run)
        r = subprocess.run(["bash", c.SCRIPT, *extra, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()

    def test_k1_changed_passing_test_is_a_pass(self):
        repo, base, head = self.repo("k1", dict(BASE_FILES, **{"tests/test_a.py": c.THREE}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertTrue(out.startswith("QA local %s PASS clark; tests: test_a.py ok; core_select ok; ci_scan ok; merge clean; CI not run (local)" % head[:8]), out)

    def test_k2_failing_changed_test(self):
        bad = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_x(self):\n        self.fail('no')\n"
        repo, base, head = self.repo("k2", dict(BASE_FILES, **{"tests/test_a.py": bad}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 1, out)
        self.assertEqual(out, "QA local %s QA_FAILED tests:test_a.py" % head[:8])

    def test_k3_gate_and_runner_args(self):
        repo, base, head = self.repo("k3", dict(BASE_FILES, **{"tests/test_a.py": c.THREE}))
        self.qa(repo, base, head)
        log = open(os.path.join(repo, "..", "gate_k3.log")).read()
        self.assertRegex(log, r"-p 80 env -i HOME=\S+ .*python3 dev/run_tests\.py --with-quarantined test_a\.py")
        self.assertNotIn("-p 70", log)

    def test_k4_core_select_fails(self):
        repo, base, head = self.repo("k4", dict(BASE_FILES, **{"tests/test_a.py": c.THREE, "CORE_BAD": "x\n"}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED core_select" % head[:8]))

    def test_k5_ci_scan_is_the_base_copy(self):
        repo, base, head = self.repo("k5", dict(BASE_FILES, **{"tests/test_a.py": c.THREE, "secret.txt": "x\n"}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED ci_scan" % head[:8]))
        # a head that rewrites ci_scan.py to always pass does not escape the base's copy
        repo, base, head = self.repo("k5b", dict(BASE_FILES, **{"tests/test_a.py": c.THREE, "secret.txt": "x\n", "dev/tools/ci_scan.py": "import sys\nsys.exit(0)\n"}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 1, out)

    def test_k6_merge_conflict(self):
        repo, base, head = self.repo("k6", dict(BASE_FILES, **{"tests/test_a.py": c.THREE, "src/m.txt": "head\n"}))
        c.git(repo, "checkout", "-q", "-b", "main", base)
        with open(os.path.join(repo, "src", "m.txt"), "w") as fh:
            fh.write("main\n")
        c.git(repo, "commit", "-qam", "main moves")
        c.git(repo, "update-ref", "refs/remotes/origin/main", c.git(repo, "rev-parse", "HEAD"))
        rc, out = self.qa(repo, base, head)
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED merge_conflict" % head[:8]))

    def test_k7_no_changed_test(self):
        repo, base, head = self.repo("k7", dict(BASE_FILES, **{"src/m.txt": "two\n"}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED no changed tests (nothing to run: a change with no test is not QA-passed)" % head[:8])

    def test_k8_deleted_test(self):
        repo, base, head = self.repo("k8", {"tests/test_b.py": c.TWO}, base_files=dict(BASE_FILES, **{"tests/test_b.py": c.TWO}), delete=("tests/test_a.py",))
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 1, out)
        self.assertIn("QA_FAILED", out)
        self.assertIn("test_deleted:test_a.py", out)

    def test_k9_tests_run_of_the_head(self):
        repo, base, head = self.repo("k9", dict(BASE_FILES, **{"tests/test_a.py": c.THREE}))
        rc, out = self.qa(repo, base, head, run="completed success")
        self.assertEqual(rc, 0, out)
        self.assertIn("; ci pass;", out)
        rc, out = self.qa(repo, base, head, run="completed failure")
        self.assertEqual((rc, out), (1, "QA local %s QA_FAILED ci" % head[:8]))
        for run in ("in_progress ", "none"):
            rc, out = self.qa(repo, base, head, run=run)
            self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED ci" % head[:8]))

    def test_k10_gate_not_started_is_not_checked(self):
        gate = os.path.join(self.tmp.name, "gate75.sh")
        with open(gate, "w") as fh:
            fh.write("#!/bin/bash\nexit 75\n")
        repo, base, head = self.repo("k10", dict(BASE_FILES, **{"tests/test_a.py": c.THREE}))
        rc, out = self.qa(repo, base, head, gate=gate)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT_CHECKED tests:test_a.py", out)
        self.assertNotIn("PASS", out)

    def test_k11_engine_layout_is_unaffected(self):
        files = {"engine/tests/test_a.py": c.TWO}
        repo, base, head = self.repo("k11", {"engine/tests/test_a.py": c.THREE}, base_files=files)
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=self.gate, HONESTY=c.HONESTY, GATE_LOG=os.devnull)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", c.SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("clark", r.stdout)

    def test_k12_outside_tests_dir_is_not_checked_and_no_pass_word(self):
        repo, base, head = self.repo("k12", dict(BASE_FILES, **{"tests/test_a.py": c.THREE, "dev/tools/test_z.py": c.TWO}))
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 2, out)
        self.assertNotIn("PASS", out)


if __name__ == "__main__":
    unittest.main()
