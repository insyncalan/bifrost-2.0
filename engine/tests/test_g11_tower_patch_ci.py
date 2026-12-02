"""Row 1941 (G11): the tower-patch test files run in Bifrost CI, each file alone.
Fixture files live in a temporary folder; nothing reads GitHub, the live KV or a live tower file."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
RUNNER = os.path.join(ROOT, "tools", "tower_patch_tests.py")
YML = os.path.join(ROOT, ".github", "workflows", "bifrost-ci.yml")
REAL = os.path.join(ROOT, "tower-patch")

OK = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"
BAD = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail('boom')\n"
EMPTY = "import unittest\n"
SKIPS = ("import unittest\nclass T(unittest.TestCase):\n"
         "    @unittest.skip('no live file')\n    def test_a(self): pass\n"
         "    @unittest.skip('no live file')\n    def test_b(self): pass\n"
         "    def test_c(self): pass\n")


def run(folder, *extra, env=None):
    e = dict(os.environ if env is None else env)
    return subprocess.run([sys.executable, RUNNER, folder] + list(extra), capture_output=True, text=True, env=e, timeout=120)


class Runner(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def put(self, name, text):
        with open(os.path.join(self.d.name, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_every_test_file_is_found_and_run(self):
        n = len([f for f in os.listdir(REAL) if re.fullmatch(r"test_.*\.py", f)])
        self.assertGreaterEqual(n, 18)
        for name in ("test_one.py", "test_two.py", "test_three.py"):
            self.put(name, OK)
        self.put("helper.py", BAD)   # not a test file: never run
        r = run(self.d.name)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for name in ("test_one", "test_two", "test_three"):
            self.assertIn(name, r.stdout)
        self.assertNotIn("helper", r.stdout)
        self.put("test_four.py", OK)   # a new file is run with no list edited
        self.assertIn("test_four", run(self.d.name).stdout)

    def test_each_file_runs_in_its_own_process(self):
        flag = os.path.join(self.d.name, "flag.txt")
        self.put("test_a_first.py", "import os, unittest\nclass T(unittest.TestCase):\n    def test_set(self):\n"
                 "        os.environ['G11_SEEN'] = '1'\n        open(%r, 'w').write('x')\n" % flag)
        self.put("test_b_second.py", "import os, unittest\nclass T(unittest.TestCase):\n    def test_needs_first(self):\n"
                 "        self.assertEqual(os.environ.get('G11_SEEN'), '1')\n")
        r = run(self.d.name)
        self.assertTrue(os.path.isfile(flag))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("test_b_second", r.stdout)

    def test_a_failing_file_fails_the_run_after_all_files(self):
        self.put("test_a_pass.py", OK)
        self.put("test_b_fail.py", BAD)
        self.put("test_c_pass.py", OK)
        r = run(self.d.name)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(re.findall(r"^(?:ok|FAIL)\s+test_", r.stdout, re.M)), 3, r.stdout)
        self.assertRegex(r.stdout, r"(?m)^FAIL\s+test_b_fail\b")
        self.assertRegex(r.stdout, r"(?m)^ok\s+test_c_pass\b")

    def test_nothing_run_is_a_failure(self):
        r = run(self.d.name)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.put("test_zero.py", EMPTY)
        r = run(self.d.name)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertRegex(r.stdout, r"(?m)^FAIL\s+test_zero\b")

    def test_each_file_line_counts_run_and_skipped_tests(self):
        self.put("test_skips.py", SKIPS)
        self.put("test_plain.py", OK)
        r = run(self.d.name)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"(?m)^ok\s+test_skips\s+run=3\s+skipped=2\b")
        self.assertRegex(r.stdout, r"(?m)^ok\s+test_plain\s+run=1\s+skipped=0\b")
        self.assertRegex(r.stdout, r"(?m)^total\s+files=2\s+run=4\s+skipped=2\s+failed=0\b")

    def test_a_hung_file_is_a_failed_file(self):
        self.put("test_hang.py", "import time, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        time.sleep(60)\n")
        self.put("test_fine.py", OK)
        r = run(self.d.name, "--timeout", "2")
        self.assertEqual(r.returncode, 1)
        self.assertRegex(r.stdout, r"(?m)^FAIL\s+test_hang\b")
        self.assertRegex(r.stdout, r"(?m)^ok\s+test_fine\b")

    def test_the_env_is_clean_and_home_is_empty(self):
        self.put("test_env.py", "import os, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                 "        for k in ('WO_BASE', 'LEDGER_CMDS_BASE', 'LEDGER_GUARD_BASE'):\n"
                 "            self.assertNotIn(k, os.environ)\n"
                 "        self.assertEqual(os.listdir(os.environ['HOME']), [])\n")
        e = dict(os.environ, WO_BASE="/x", LEDGER_CMDS_BASE="/y", LEDGER_GUARD_BASE="/z")
        r = run(self.d.name, env=e)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


def _engine_job():
    with open(YML, encoding="utf-8") as f:
        t = f.read()
    m = re.search(r"(?ms)^  engine:\n(.*?)(?=^  \S|\Z)", t)
    assert m, "no engine job"
    return m.group(1)


class Workflow(unittest.TestCase):
    def test_the_step_gives_no_tower_path_and_no_secret(self):
        job = _engine_job()
        i = job.index("tools/tower_patch_tests.py")
        step = re.split(r"(?m)^      - ", job[:i])[-1] + re.split(r"(?m)^      - ", job[i:])[0]
        for k in ("WO_BASE", "LEDGER_CMDS_BASE", "LEDGER_GUARD_BASE", "secrets.", "env:"):
            self.assertNotIn(k, step)

    def test_the_engine_job_runs_the_runner(self):
        job = _engine_job()
        steps = re.split(r"(?m)^      - ", job)
        mine = [s for s in steps if re.search(r"(?m)^\s*(?:run:\s*)?python3 tools/tower_patch_tests\.py\s*$", s)]
        self.assertEqual(len(mine), 1, job)
        self.assertNotIn("continue-on-error", mine[0])
        self.assertNotIn("continue-on-error", job)


if __name__ == "__main__":
    unittest.main()
