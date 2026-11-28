"""W5-2: the tests-first proof reads the diff (named tests added or changed), never a run on the base sha."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest

from bifrost import build

OLD = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(1)\n\n    def test_b(self):\n        self.assertTrue(2)\n"
NEW = OLD.replace("assertTrue(2)", "assertTrue(3)") + "\n    def test_c(self):\n        self.assertTrue(4)\n"
HEAD = "b" * 40
NAMED = ["tests/test_x.py::test_b", "tests/test_x.py::test_c"]


def git(repo, *a):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@x", *a], check=True, capture_output=True)


class TestsFirst(unittest.TestCase):
    def facts(self, **more):
        f = {"ticket": "1712", "head": HEAD, "ready_for_qa": {"head": HEAD, "pr": 9, "ticket": "1712"}, "named_tests": NAMED,
             "tests_in_change": list(NAMED), "tests_changed": list(NAMED), "pre_ci": {"head": HEAD, "result": "pass"},
             "scan": {"head": HEAD, "result": "clean"}}
        return dict(f, **more)

    def failing(self, **more):
        got = build.exit_check(self.facts(**more))
        return got["result"], [x["check"] for x in got["failing"]]

    def test_named_tests_in_the_diff_pass_and_one_outside_it_fails(self):
        self.assertEqual(self.failing(), ("pass", []))
        self.assertEqual(self.failing(tests_changed=NAMED[:1]), ("fail", ["tests_first"]))

    def test_an_unread_diff_is_not_checked_never_a_pass(self):
        self.assertEqual(self.failing(tests_changed=None), ("fail", ["tests_first"]))

    def test_a_named_tests_value_that_is_not_a_list_is_refused(self):
        self.assertEqual(self.failing(named_tests="tests/test_x.py::test_b"), ("fail", ["named_tests_in_change", "tests_first"]))

    def test_tests_changed_reads_added_and_edited_tests_from_git(self):
        with tempfile.TemporaryDirectory() as repo:
            git(repo, "init", "-q", "-b", "main")
            os.makedirs(os.path.join(repo, "engine", "tests"))
            path = os.path.join(repo, "engine", "tests", "test_x.py")
            with open(path, "w") as fh:
                fh.write(OLD)
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
            git(repo, "checkout", "-qb", "pr")
            with open(path, "w") as fh:
                fh.write(NEW)
            git(repo, "commit", "-qam", "change")
            self.assertEqual(build.tests_changed(repo, "main", "pr"), NAMED)


class ExitCommand(unittest.TestCase):
    """The production path: build.main(<ledger>, "exit", <facts>, "--repo", <clone>) reads the tests-first proof from git."""
    def run_exit(self, named):
        from bifrost import dume
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            os.makedirs(os.path.join(repo, "engine", "tests"))
            git(repo, "init", "-q", "-b", "main")
            path = os.path.join(repo, "engine", "tests", "test_x.py")
            with open(path, "w") as fh:
                fh.write(OLD)
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
            base = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
            git(repo, "checkout", "-qb", "pr")
            with open(path, "w") as fh:
                fh.write(NEW)
            git(repo, "commit", "-qam", "change")
            head = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
            ledger = os.path.join(d, "ledger.db")
            dume.Gateway(ledger).close()
            facts = {"ticket": "1712", "head": head, "base_sha": base, "ready_for_qa": {"head": head, "pr": 9, "ticket": "1712"}, "named_tests": named,
                     "tests_in_change": named, "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": "clean"}}
            with open(os.path.join(d, "facts.json"), "w") as fh:
                json.dump(facts, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = build.main([ledger, "exit", os.path.join(d, "facts.json"), "--repo", repo, "--now", "1795000000"])
            return code, out.getvalue()

    def test_a_named_test_in_the_diff_passes_and_one_not_in_it_fails(self):
        self.assertEqual(self.run_exit(NAMED)[0], 0)
        code, printed = self.run_exit(NAMED + ["tests/test_x.py::test_a"])
        self.assertEqual(code, 1)
        self.assertIn("tests_first", printed)


if __name__ == "__main__":
    unittest.main()
