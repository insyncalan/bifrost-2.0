"""P6 plan box that had no test: P6-05 (the delta read covers new commits only; a merge of main is not a new commit). Fixtures only: a scratch git repository."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A, B = "a" * 40, "b" * 40


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def commit(repo, name, text, msg):
    Path(repo, name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


class DeltaReadNewCommitsOnly(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa
        d = tempfile.TemporaryDirectory(prefix="p6nt-")
        self.addCleanup(d.cleanup)
        self.repo = d.name
        git(self.repo, "init", "-q", "-b", "main")
        commit(self.repo, "a.txt", "one\n", "base")
        git(self.repo, "checkout", "-q", "-b", "row-1712")
        self.old = commit(self.repo, "b.txt", "work\n", "work")
        git(self.repo, "checkout", "-q", "main")
        commit(self.repo, "c.txt", "main\n", "main moves")
        git(self.repo, "checkout", "-q", "row-1712")

    def test_p6_05_a_merge_of_main_is_not_a_new_commit_and_a_commit_of_the_builder_is(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge main into row 1712", "main")
        merged = git(self.repo, "rev-parse", "HEAD")
        self.assertTrue(self.qa.is_merge_of_main(self.repo, self.old, merged, "main"))
        built = commit(self.repo, "d.txt", "more\n", "more work")
        self.assertFalse(self.qa.is_merge_of_main(self.repo, merged, built, "main"))
        self.assertFalse(self.qa.is_merge_of_main(self.repo, self.old, built, "main"))

    def test_p6_05_the_delta_after_a_new_commit_is_that_commit_and_the_read_is_not_carried(self):
        built = commit(self.repo, "d.txt", "more\n", "more work")
        self.assertEqual(git(self.repo, "rev-list", f"{self.old}..{built}").split(), [built])
        events = [{"kind": "QA_CHECK_RESULT", "check": "read", "head": self.old, "result": "pass", "run_id": 1, "finished_at": "2026-11-27T02:00:00+04:00"},
                  {"kind": "HEAD_CHANGED", "head": built, "merge_of_main": False, "from": self.old}]
        self.assertEqual(self.qa.results(events).get(built, {}), {})

    def test_p6_05_a_merge_with_a_new_commit_after_it_has_only_the_new_commit_in_the_delta(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge main into row 1712", "main")
        merged = git(self.repo, "rev-parse", "HEAD")
        built = commit(self.repo, "d.txt", "more\n", "more work")
        events = [{"kind": "QA_CHECK_RESULT", "check": "read", "head": self.old, "result": "pass", "run_id": 1, "finished_at": "2026-11-27T02:00:00+04:00"},
                  {"kind": "HEAD_CHANGED", "head": merged, "merge_of_main": True, "from": self.old},
                  {"kind": "HEAD_CHANGED", "head": built, "merge_of_main": False, "from": merged}]
        got = self.qa.results(events)
        self.assertEqual(got[merged]["read"]["carried_from"], self.old)
        self.assertNotIn("read", got.get(built, {}))
        self.assertEqual(git(self.repo, "rev-list", "--no-merges", "--first-parent", f"{merged}..{built}").split(), [built])


if __name__ == "__main__":
    unittest.main()
