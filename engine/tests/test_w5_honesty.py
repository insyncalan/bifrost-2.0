"""W5-3: the bifrost honesty check reads engine/tests/*.py (a copy reading tests/*.py passed vacuously on bifrost PRs)."""
import os
import subprocess
import sys
import tempfile
import unittest

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "honesty_check.py")
OLD = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(1)\n\n    def test_b(self):\n        self.assertTrue(2)\n"
NEW = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(1)\n"


def git(repo, *a):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@x", *a], check=True, capture_output=True)


class Honesty(unittest.TestCase):
    def run_check(self, folder, new):
        with tempfile.TemporaryDirectory() as repo:
            git(repo, "init", "-q", "-b", "main")
            os.makedirs(os.path.join(repo, folder))
            path = os.path.join(repo, folder, "test_x.py")
            open(path, "w").write(OLD)
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
            git(repo, "checkout", "-qb", "pr")
            open(path, "w").write(new)
            git(repo, "commit", "-qam", "change")
            r = subprocess.run([sys.executable, TOOL, "--repo", repo, "--base", "main", "--head", "pr"], capture_output=True, text=True)
            return r.returncode, r.stdout

    def test_a_deleted_test_in_engine_tests_is_caught(self):
        code, out = self.run_check("engine/tests", NEW)
        self.assertEqual(code, 1)
        self.assertIn("test_b", out)

    def test_an_unchanged_test_file_passes_and_the_old_path_is_not_read(self):
        self.assertEqual(self.run_check("engine/tests", OLD + "\n")[0], 0)
        self.assertEqual(self.run_check("tests", NEW)[0], 0)


if __name__ == "__main__":
    unittest.main()
