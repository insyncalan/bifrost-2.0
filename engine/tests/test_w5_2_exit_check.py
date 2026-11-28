"""W5-2: the exit check reads the named tests in the diff (no run on the base sha). One functional test per done box, plus the bad inputs."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest

from bifrost import exit_check as x

HEAD = "b" * 40
NAMED = ["tests/test_x.py::test_b", "tests/test_x.py::test_c"]
OLD = "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(1)\n\n    def test_b(self):\n        self.assertTrue(2)\n"
NEW = OLD.replace("assertTrue(2)", "assertTrue(3)") + "\n    def test_c(self):\n        self.assertTrue(4)\n"


def git(repo, *a):
    return subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@x", *a], check=True, capture_output=True, text=True).stdout.strip()


def facts(**more):
    f = {"ticket": "1712", "head": HEAD, "ready_for_qa": {"head": HEAD, "pr": 9, "ticket": "1712"}, "named_tests": NAMED, "tests_in_change": list(NAMED),
         "tests_changed": list(NAMED), "pre_ci": {"head": HEAD, "result": "pass"}, "scan": {"head": HEAD, "result": "clean"}}
    return dict(f, **more)


def failing(**more):
    got = x.exit_check(facts(**more))
    return got["result"], [c["check"] for c in got["failing"]]


class Checks(unittest.TestCase):
    def test_all_five_pass_on_one_head(self):
        self.assertEqual(failing(), ("pass", []))

    def test_done_signal_must_be_on_this_head_and_linked(self):
        self.assertEqual(failing(ready_for_qa=None), ("fail", ["done_signal"]))
        self.assertEqual(failing(ready_for_qa={"head": "c" * 40, "pr": 9, "ticket": "1712"}), ("fail", ["done_signal"]))
        self.assertEqual(failing(ready_for_qa={"head": HEAD, "pr": 9, "ticket": "9999"}), ("fail", ["done_signal"]))

    def test_named_test_outside_the_change_or_the_diff_fails(self):
        self.assertEqual(failing(tests_in_change=NAMED[:1]), ("fail", ["named_tests_in_change"]))
        self.assertEqual(failing(tests_changed=NAMED[:1]), ("fail", ["tests_first"]))

    def test_unread_facts_are_not_checked_never_a_pass(self):
        self.assertEqual(failing(tests_changed=None), ("fail", ["tests_first"]))
        self.assertEqual(failing(named_tests="tests/test_x.py::test_b"), ("fail", ["named_tests_in_change", "tests_first"]))
        self.assertEqual(failing(named_tests=[]), ("fail", ["named_tests_in_change", "tests_first"]))
        self.assertEqual(failing(pre_ci=None, scan=None), ("fail", ["pre_ci_green", "scan_clean"]))

    def test_pre_ci_and_scan_belong_to_the_head(self):
        self.assertEqual(failing(pre_ci={"head": "c" * 40, "result": "pass"}), ("fail", ["pre_ci_green"]))
        self.assertEqual(failing(pre_ci={"head": HEAD, "result": "fail"}, scan={"head": HEAD, "result": "dirty"}), ("fail", ["pre_ci_green", "scan_clean"]))

    def test_no_head_is_never_a_pass(self):
        got = x.exit_check(facts(head=None, ready_for_qa={"head": None, "pr": 9, "ticket": "1712"}, pre_ci={"head": None, "result": "pass"}, scan={"head": None, "result": "clean"}))
        self.assertEqual((got["result"], [c["check"] for c in got["failing"]]), ("fail", ["done_signal", "pre_ci_green", "scan_clean"]))


class Command(unittest.TestCase):
    """The production path: main(<facts>, --repo <clone>) reads tests_changed from git."""
    def run_main(self, named):
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            os.makedirs(os.path.join(repo, "engine", "tests"))
            git(repo, "init", "-q", "-b", "main")
            path = os.path.join(repo, "engine", "tests", "test_x.py")
            with open(path, "w") as fh:
                fh.write(OLD)
            git(repo, "add", "-A"); git(repo, "commit", "-qm", "base")
            base = git(repo, "rev-parse", "HEAD")
            git(repo, "checkout", "-qb", "pr")
            with open(path, "w") as fh:
                fh.write(NEW)
            git(repo, "commit", "-qam", "change")
            head = git(repo, "rev-parse", "HEAD")
            f = facts(head=head, base_sha=base, named_tests=named, tests_in_change=named, ready_for_qa={"head": head, "pr": 9, "ticket": "1712"},
                      pre_ci={"head": head, "result": "pass"}, scan={"head": head, "result": "clean"})
            fp = os.path.join(d, "facts.json")
            with open(fp, "w") as fh:
                json.dump(f, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = x.main([fp, "--repo", repo])
            return code, out.getvalue()

    def test_named_test_in_the_diff_passes_and_one_not_in_it_fails(self):
        self.assertEqual(self.run_main(NAMED)[0], 0)
        code, printed = self.run_main(NAMED + ["tests/test_x.py::test_a"])
        self.assertEqual(code, 1)
        self.assertIn("tests_first", printed)

    def test_a_missing_facts_file_could_not_run(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(x.main(["/nonexistent/facts.json"]), 2)


if __name__ == "__main__":
    unittest.main()
