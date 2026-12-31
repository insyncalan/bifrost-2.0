"""Wanda P0 (WO-M85573): merged_catchup took a row's PR only from the 3-day merged feed, so rows 2418/2419 (#1448/#1449, merged 22-12) could never be caught up.
merged_catchup --read-old N proves a stage 1/2 row whose PR is not in the feeds merged by ONE read of its own PR (the way merged_to_5 --read-old does for stage 4), at most N reads a run, then the usual rules (signed done-check, title Row <t>, head) decide.
A row with no repo in gh_state is read in each known repo and counts only where the PR is MERGED and titled for the row; two hits are NOT CHECKED. Read only; nothing is written by the reading."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import merged_catchup as mc  # noqa: E402
import merged_to_5 as m5  # noqa: E402
from tests.test_defect_merged_catchup import Fake, done, row  # noqa: E402

HEAD = "ab12cd34" + "0" * 32
BIF, CLK = m5.KNOWN_REPOS


def detail(n=1448, title="Row 2418: x", merged=True, head=HEAD, at="2026-12-22T04:50:55Z"):
    return {"status": "done", "detail": {"pr": {"number": n, "title": title, "state": "closed", "merged": merged, "merged_at": at if merged else None, "merge_commit_sha": "e" * 40, "head_sha": head}}}


class Getter:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, n, repo):
        self.calls.append((n, repo))
        a = self.answers.get((n, repo), self.answers.get(n))
        if isinstance(a, Exception):
            raise a
        return a


def r2418(**kw):
    return dict(row(1, pr=1448), **kw)


class ReadMissing(unittest.TestCase):
    def test_a_row_pr_not_in_the_feed_is_read_and_becomes_a_merged_record(self):
        g = Getter({(1448, BIF): detail()})
        more, lines = mc.read_missing({"2418": r2418()}, {}, g, 5)
        self.assertEqual(lines, [])
        rec = more["1448"]
        self.assertEqual((rec["state"], rec["pr"], rec["repo"], rec["head_sha"], rec["title_row"][0]), ("MERGED", 1448, BIF, HEAD, "2418"))

    def test_the_read_record_gives_a_candidate_with_a_signed_done_check(self):
        g = Getter({(1448, BIF): detail()})
        more, _ = mc.read_missing({"2418": r2418()}, {}, g, 5)
        with tempfile.TemporaryDirectory() as d:
            done(d, "2418", "APPROVE-DONECHECK ab12cd34 by Romanoff (row 2418)\n")
            kind, c, line = mc.plan_row("2418", r2418(), more, d)
        self.assertEqual((kind, c["pr"], c["repo"]), ("candidate", 1448, BIF))

    def test_a_row_with_a_repo_reads_only_that_repo(self):
        g = Getter({(7, CLK): detail(7, "Row 1: x")})
        r = dict(row(1, pr=7), gh_state={"repo": CLK})
        more, lines = mc.read_missing({"1": r}, {}, g, 5)
        self.assertEqual(g.calls, [(7, CLK)])
        self.assertIn(m5.repo_key(CLK, 7), more)

    def test_a_pr_already_in_the_feed_is_not_read(self):
        g = Getter({})
        more, lines = mc.read_missing({"2418": r2418()}, {"1448": {"pr": 1448, "repo": BIF, "state": "MERGED"}}, g, 5)
        self.assertEqual((g.calls, more, lines), ([], {}, []))

    def test_a_pr_that_is_not_merged_is_not_checked(self):
        more, lines = mc.read_missing({"2418": r2418()}, {}, Getter({1448: detail(merged=False)}), 5)
        self.assertEqual(more, {})
        self.assertTrue(lines and all(x.startswith("NOT CHECKED: ticket 2418:") for x in lines))

    def test_a_title_for_another_row_is_not_taken_when_the_repo_is_unknown(self):
        more, lines = mc.read_missing({"2418": r2418()}, {}, Getter({1448: detail(title="Row 9: other")}), 5)
        self.assertEqual(more, {})
        self.assertTrue(lines)

    def test_two_repos_both_merged_and_titled_for_the_row_is_ambiguous(self):
        more, lines = mc.read_missing({"2418": r2418()}, {}, Getter({1448: detail()}), 5)
        self.assertEqual(more, {})
        self.assertTrue(any("both" in x or "ambiguous" in x for x in lines), lines)

    def test_a_failed_read_is_not_checked_and_the_next_row_goes_on(self):
        rows = {"2418": r2418(), "2419": dict(row(1, pr=1449))}
        g = Getter({(1448, BIF): RuntimeError("boom"), (1449, BIF): detail(1449, "Row 2419: y")})
        more, lines = mc.read_missing(rows, {}, g, 9)
        self.assertIn("1449", more)
        self.assertTrue(any("2418" in x and "NOT CHECKED" in x for x in lines))

    def test_the_cap_limits_the_reads(self):
        rows = {"2418": r2418(), "2419": dict(row(1, pr=1449))}
        g = Getter({1448: detail(), 1449: detail(1449, "Row 2419: y")})
        mc.read_missing(rows, {}, g, 1)
        self.assertEqual(len(g.calls), 1)

    def test_a_row_at_another_stage_or_without_a_pr_is_not_read(self):
        g = Getter({})
        mc.read_missing({"1": row(3), "2": dict(row(1), pr=None)}, {}, g, 5)
        self.assertEqual(g.calls, [])


class Main(unittest.TestCase):
    def test_read_old_option_is_bounded(self):
        for bad in ("21", "-1"):
            with self.assertRaises(SystemExit):
                mc.main(["--prs", "x", "--read-old", bad], opener=lambda n: None, out=lambda s: None)


if __name__ == "__main__":
    unittest.main()
