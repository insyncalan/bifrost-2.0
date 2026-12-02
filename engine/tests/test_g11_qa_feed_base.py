"""Row 1904 follow-up (Romanoff 02-12 13:38): the base of the diff in qa_feed is `git merge-base origin/main <head>` in start.repo, NEVER start.base of the facts file;
no merge-base = Cannot (the need is not made, NOT CHECKED, the ticket loses its reads, order and apply steps). Fakes only; no git is run."""
import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import qa_feed  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import qa_tick as cli  # noqa: E402
from tests.test_g11_qa_feed import B, DIR, H, H8, NOW, DIFF, facts, ghfile, row  # noqa: E402

MB = "c" * 40      # the merge-base the fake git answers; never B (the facts file's own base) and never H


class Env:
    def __init__(self, base=MB, diff="web/page.html"):
        self.base, self.diff, self.diffs, self.bases = base, diff, [], []

    def load(self, path):
        return copy.deepcopy(ghfile())

    def numstat(self, repo, base, head):
        self.diffs.append((repo, base, head))
        return DIFF[self.diff]

    def merge_base(self, repo, head):
        self.bases.append((repo, head))
        if isinstance(self.base, Exception):
            raise self.base
        return self.base


class Base(unittest.TestCase):
    def need(self, env, f=None):
        return qa_feed.need_of("1", row(), f or facts(), env.numstat, env.merge_base)

    def test_the_diff_is_taken_from_the_merge_base_not_from_start_base(self):
        env = Env()
        need, head = self.need(env)
        self.assertEqual(env.bases, [("/r", H)])
        self.assertEqual(env.diffs, [("/r", MB, H)])
        self.assertNotEqual(env.diffs[0][1], B)
        self.assertEqual((need["read"], need["by_eye"]), (True, True))      # web/page.html, as with the old base

    def test_start_base_is_ignored_missing_wrong_or_hostile(self):
        for name, mut in (("missing", lambda s: s.pop("base")), ("not hex", lambda s: s.update(base="zz")), ("list", lambda s: s.update(base=["x"])), ("None", lambda s: s.update(base=None)), ("huge int", lambda s: s.update(base=10 ** 400))):
            with self.subTest(name):
                f = facts()
                mut(f["start"])
                env = Env()
                self.need(env, f)
                self.assertEqual(env.diffs, [("/r", MB, H)])

    def test_no_merge_base_is_cannot_and_no_diff_is_read(self):
        for name, v in (("raises", RuntimeError("no origin/main")), ("None", None), ("empty", ""), ("not 40 hex", "abc"), ("upper case", "C" * 40), ("a list", [MB]), ("int", 7)):
            with self.subTest(name):
                env = Env(base=v)
                with self.assertRaises(qa_feed.Cannot):
                    self.need(env)
                self.assertEqual(env.diffs, [])

    def test_no_merge_base_reader_is_cannot(self):
        with self.assertRaises(qa_feed.Cannot):
            qa_feed.need_of("1", row(), facts(), Env().numstat)

    def test_no_start_repo_is_still_cannot_and_the_reader_is_not_asked(self):
        f = facts()
        f["start"].pop("repo")
        env = Env()
        with self.assertRaises(qa_feed.Cannot):
            self.need(env, f)
        self.assertEqual(env.bases, [])

    def test_a_ticket_with_no_merge_base_loses_its_steps_in_feed_all(self):
        env = Env(base=RuntimeError("x"))
        f, nc, refused, notes = qa_feed.feed_all({"1": row()}, ["1"], {"1": facts()}, DIR, env.numstat, env.load, env.merge_base)
        self.assertEqual(sorted(f["1"]), ["named", "start"])
        self.assertTrue(any(n.startswith("NOT CHECKED: ticket 1: need not made: ") for n in nc), nc)

    def test_the_cli_default_reads_git_merge_base_of_origin_main(self):
        import inspect
        self.assertIs(inspect.signature(cli.run_kv).parameters["merge_base"].default, cli.git_merge_base)
        calls = []
        real = cli.subprocess.run

        class R:
            returncode, stdout = 0, MB + "\n"
        cli.subprocess.run = lambda cmd, **kw: (calls.append(cmd), R())[1]
        try:
            self.assertEqual(cli.git_merge_base("/r", H), MB)
        finally:
            cli.subprocess.run = real
        self.assertEqual(calls, [["git", "-C", "/r", "merge-base", "origin/main", H]])

    def test_git_merge_base_failure_raises(self):
        real = cli.subprocess.run

        class R:
            returncode, stdout = 1, ""
        cli.subprocess.run = lambda cmd, **kw: R()
        try:
            with self.assertRaises(Exception):
                cli.git_merge_base("/r", H)
        finally:
            cli.subprocess.run = real


if __name__ == "__main__":
    unittest.main()
