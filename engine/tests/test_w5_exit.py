"""W5-2: the tests-first proof reads the diff (named tests added or changed), never a run on the base sha."""
import os
import subprocess
import tempfile
import unittest

from bifrost import build

OLD = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(1)\n\n    def test_b(self):\n        self.assertTrue(2)\n"
NEW = OLD.replace("assertTrue(2)", "assertTrue(3)") + "\n    def test_c(self):\n        self.assertTrue(4)\n"
HEAD = "b" * 40


def git(repo, *a):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@x", *a], check=True, capture_output=True)


class TestsFirst(unittest.TestCase):
    def facts(self, **more):
        f = {"ticket": "1712", "head": HEAD, "ready_for_qa": {"head": HEAD, "pr": 9, "ticket": "1712"}, "named_tests": ["test_b", "test_c"],
             "tests_in_change": ["test_b", "test_c"], "tests_changed": ["test_b", "test_c"], "pre_ci": {"head": HEAD, "result": "pass"},
             "scan": {"head": HEAD, "result": "clean"}}
        return dict(f, **more)

    def failing(self, **more):
        got = build.exit_check(self.facts(**more))
        return got["result"], [x["check"] for x in got["failing"]]

    def test_named_tests_in_the_diff_pass_and_one_outside_it_fails(self):
        self.assertEqual(self.failing(), ("pass", []))
        self.assertEqual(self.failing(tests_changed=["test_b"]), ("fail", ["tests_first"]))

    def test_an_unread_diff_is_not_checked_never_a_pass(self):
        self.assertEqual(self.failing(tests_changed=None), ("fail", ["tests_first"]))

    def test_tests_changed_reads_added_and_edited_tests_from_git(self):
        with tempfile.TemporaryDirectory() as repo:
            git(repo, "init", "-q", "-b", "main")
            os.makedirs(os.path.join(repo, "engine", "tests"))
            path = os.path.join(repo, "engine", "tests", "test_x.py")
            open(path, "w").write(OLD)
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
            git(repo, "checkout", "-qb", "pr")
            open(path, "w").write(NEW)
            git(repo, "commit", "-qam", "change")
            self.assertEqual(build.tests_changed(repo, "main", "pr"), ["test_b", "test_c"])


if __name__ == "__main__":
    unittest.main()
