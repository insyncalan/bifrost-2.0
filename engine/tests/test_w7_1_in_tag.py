"""W7-1: the release check. A Merged row whose merge sha is an ancestor of the tag is Released; the rest stay Merged and are listed."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from release import in_tag  # noqa: E402

ENV = {"GIT_AUTHOR_NAME": "clark", "GIT_AUTHOR_EMAIL": "clark@users.noreply.github.com",
       "GIT_COMMITTER_NAME": "clark", "GIT_COMMITTER_EMAIL": "clark@users.noreply.github.com"}


class Recorder:
    """a run stub that records every git command and runs nothing"""
    def __init__(self):
        self.calls = []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        raise AssertionError("git must not run: %r" % (cmd,))


class InTag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = cls.tmp.name
        env = dict(os.environ, **ENV)

        def git(*a):
            return subprocess.run(["git", "-C", cls.repo, *a], check=True, capture_output=True, text=True, env=env).stdout.strip()
        git("init", "-q")
        shas = []
        for name in "ABC":
            open(os.path.join(cls.repo, name), "w").write(name)
            git("add", name)
            git("commit", "-q", "-m", name)
            shas.append(git("rev-parse", "HEAD"))
            if name == "B":
                git("tag", "v1")
        cls.a, cls.b, cls.c = shas

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def rows(self, *shas):
        return [{"ticket": "T%d" % i, "merge_sha": s} for i, s in enumerate(shas)]

    def test_in_tag_released_after_tag_listed(self):
        r = in_tag.check_tag(self.rows(self.a, self.b, self.c), "v1", self.repo)
        self.assertEqual(r["released"], ["T0", "T1"])
        self.assertEqual(r["not_in_tag"], [{"ticket": "T2", "merge_sha": self.c}])
        self.assertEqual(r["not_checked"], [])

    def test_sha_not_in_repo_is_not_checked(self):
        r = in_tag.check_tag(self.rows("1" * 40), "v1", self.repo)
        self.assertEqual((r["released"], r["not_in_tag"]), ([], []))
        self.assertEqual(r["not_checked"][0]["ticket"], "T0")
        self.assertTrue(r["not_checked"][0]["reason"])

    def test_missing_tag_is_not_checked(self):
        r = in_tag.check_tag(self.rows(self.a), "v9", self.repo)
        self.assertEqual((r["released"], r["not_in_tag"]), ([], []))
        self.assertEqual(len(r["not_checked"]), 1)

    def test_bad_values_never_reach_git(self):
        rec = Recorder()
        for bad in ("", "abc123", "z" * 40, "--all", "HEAD", None, 7):
            r = in_tag.check_tag(self.rows(bad), "v1", self.repo, run=rec)
            self.assertEqual(r["not_checked"][0]["ticket"], "T0", bad)
            self.assertTrue(r["not_checked"][0]["reason"])
            self.assertEqual((r["released"], r["not_in_tag"]), ([], []))
        for tag in ("-x", "", None):
            r = in_tag.check_tag(self.rows(self.a), tag, self.repo, run=rec)
            self.assertEqual(len(r["not_checked"]), 1, tag)
        self.assertEqual(rec.calls, [])

    def test_empty_rows(self):
        self.assertEqual(in_tag.check_tag([], "v1", self.repo),
                         {"released": [], "not_in_tag": [], "not_checked": [], "notes": []})

    def test_failed_done_check_in_tag_stays_released_with_note(self):
        r = in_tag.check_tag(self.rows(self.a, self.c), "v1", self.repo, done_check_failed={"T0", "T1"})
        self.assertEqual(r["released"], ["T0"])
        self.assertEqual(r["notes"], [{"ticket": "T0", "note": "merge done-check failed"}])
        self.assertEqual(r["not_in_tag"], [{"ticket": "T1", "merge_sha": self.c}])


if __name__ == "__main__":
    unittest.main()
