"""Row parts (Jarvis WO-M74513 / WO-M74510): rows 2398 and 2415 have TWO merged PRs titled for the row. merged_to_5 (row 2297 AP4) moves such a row only when every earlier PR is in row['parts'] and the row's pr has the
strictly latest merged_at, and NOTHING in bifrost wrote `parts`. tools/row_parts.py writes it through the guard from the merged feed, never from typed numbers: the PRs of the feed titled `Row <ticket>` in the row's repo, all
merged; the row's pr must be the one with the latest merged_at; parts = the other PRs (joined with any already there). Dry by default; one compare-and-set write; stage, pr and every other field untouched; a stage
outside 2 to 4, a row PR that is not the latest, one PR only, an unknown PR or an unreadable row = a line, nothing written. Fake KV under the real guard; no GitHub."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import feed_of, rec  # noqa: E402
import merged_to_5 as m5  # noqa: E402
import row_parts as rp  # noqa: E402

B = "insyncalan/bifrost-2.0"


def prs_of(*items):
    """items: (pr, merged_at, title) -> the feed map the mover reads"""
    d = {str(n): rec(pr=n, merged_at=at, title=title, repo=B) for n, at, title in items}
    return m5.feed_to_prs(feed_of(d))[0]


def row(pr, stage=4, **k):
    return dict(dict(row=1, stage=stage, pr=pr, title="t", owner="o", stage_numbering=2, gh_state={"pr": pr, "repo": B}), **k)


TWO = prs_of((7, "2026-12-01T10:00:00Z", "Row 1: first"), (8, "2026-12-02T10:00:00Z", "Row 1: follow-up"))


def go(rows, prs=TWO, tickets=("1",), apply=False):
    k = fk.kvl(rows)
    lines, nc, w = rp.run(k, tickets, prs, apply=apply)
    return k, lines, nc, w


class RowParts(unittest.TestCase):
    def test_p1_dry_says_what_it_would_write_and_writes_nothing(self):
        k, lines, nc, w = go({"1": row(8)})
        self.assertEqual((k.bucket.updates, w, nc), ([], 0, 0))
        self.assertTrue(any("would set" in x and "parts [7]" in x for x in lines), lines)

    def test_p2_apply_writes_parts_once_and_nothing_else(self):
        before = row(8)
        k, lines, nc, w = go({"1": before}, apply=True)
        self.assertEqual((k.bucket.updates, w), (["1"], 1))
        after = k.bucket.row("1")
        self.assertEqual(after["parts"], [7])
        for f in ("stage", "pr", "gh_state", "owner", "title"):
            self.assertEqual(after[f], before[f], f)
        self.assertEqual(after["fix_log"][-1]["new"], {"parts": [7]})
        self.assertEqual(m5._part_why(after, TWO["8"], [TWO["7"], TWO["8"]]), None)      # the mover's own rule now holds

    def test_p3_the_row_pr_must_be_the_latest_merged(self):
        k, lines, nc, w = go({"1": row(7)}, apply=True)      # the row still names the EARLIER PR: setpr --replace-merged first
        self.assertEqual((k.bucket.updates, w, nc), ([], 0, 1))
        self.assertTrue(any("NOT CHECKED" in x and "latest" in x for x in lines), lines)

    def test_p4_one_pr_only_is_no_change(self):
        k, lines, nc, w = go({"1": row(7)}, prs=prs_of((7, "2026-12-01T10:00:00Z", "Row 1: only")), apply=True)
        self.assertEqual((k.bucket.updates, w), ([], 0))
        self.assertTrue(any("no change" in x for x in lines), lines)

    def test_p5_only_stage_2_to_4_rows_and_known_prs(self):
        for st in (0, 1, 5, 6):
            k, lines, nc, w = go({"1": row(8, stage=st)}, apply=True)
            self.assertEqual((k.bucket.updates, w), ([], 0), st)
        k, lines, nc, w = go({"1": row(99)}, apply=True)      # the row pr is in no feed
        self.assertEqual((k.bucket.updates, w, nc), ([], 0, 1))
        k, lines, nc, w = go({}, tickets=("5",), apply=True)      # no such row
        self.assertEqual((k.bucket.updates, nc), ([], 1))

    def test_p6_already_set_is_no_change_and_a_partial_list_is_joined(self):
        k, lines, nc, w = go({"1": row(8, parts=[7])}, apply=True)
        self.assertEqual((k.bucket.updates, w), ([], 0))
        three = prs_of((6, "2026-11-30T10:00:00Z", "Row 1: zero"), (7, "2026-12-01T10:00:00Z", "Row 1: first"), (8, "2026-12-02T10:00:00Z", "Row 1: follow-up"))
        k, lines, nc, w = go({"1": row(8, parts=[7])}, prs=three, apply=True)
        self.assertEqual(k.bucket.row("1")["parts"], [6, 7])

    def test_p7_a_pr_of_another_row_or_another_repo_is_not_a_part(self):
        prs = prs_of((7, "2026-12-01T10:00:00Z", "Row 2: other row"), (8, "2026-12-02T10:00:00Z", "Row 1: mine"))
        k, lines, nc, w = go({"1": row(8)}, prs=prs, apply=True)
        self.assertEqual((k.bucket.updates, w), ([], 0))      # PR 7 is for row 2: only one PR for row 1: no change
        self.assertTrue(any("no change" in x for x in lines), lines)

    def test_p8_a_lost_race_is_retried_on_a_fresh_read(self):
        k = fk.kvl({"1": row(8)})
        hit = []

        def bump(key):
            if not hit:
                hit.append(1)
                k.bucket.d[key] = (k.bucket.d[key][0], k.bucket.d[key][1] + 1)      # another writer moved the revision
        k.bucket.before_update = bump
        lines, nc, w = rp.run(k, ("1",), TWO, apply=True)
        self.assertEqual((w, k.bucket.row("1")["parts"]), (1, [7]))


if __name__ == "__main__":
    unittest.main()
