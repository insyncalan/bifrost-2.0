"""Row 1910 follow-up: the newer-merged-PR check on a cut list, with many unrelated later merges, and against the live base.
Three misses of the first delivery (done-check not complete):
 1. the closed-PR list of insyncalan/clark is cut (complete False, result_rows_cut True, 300 of 1000 rows shown): every clark row was NOT CHECKED. The list is newest-updated first, so a cut list that reaches back past the PR's merge time still holds every later merge.
 2. more than 30 PRs merged later (related or not) refused: only PRs that name the row count, and an unrelated later merge never refuses.
 3. the NewerMerged tests ran on fixtures/ledger_guard.live-01-12.py, not on the live base (sha256 41a07ef8...), and the live-base test was skipped.
Same fake Dum-E as test_ledger_guard_newer_merged.py; no NATS, no GitHub, nothing written to the tower."""
import datetime, hashlib, os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import test_ledger_guard_newer_merged as T
BF, CLARK, MINE, LATER, OLDER = T.BF, T.CLARK, T.MINE, T.LATER, T.OLDER
LIVE_SHA = "41a07ef80c549273cee84bb6a86318aa07dbf323cbe253cd489f15710918379b"
def iso(h): return (datetime.datetime(2026, 12, 1) - datetime.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
def window(first, n, merged=(), step=1):
    """n rows in the real layout of a cut `pr list`, newest updated first (one row per `step` hours back from 2026-12-01); the numbers in `merged` are merged at their update time"""
    return [dict(number=first - i, state="closed", head_sha="a" * 40, merged_at=iso(i * step) if (first - i) in merged else None, updated_at=iso(i * step), draft=False, title="t", labels=[]) for i in range(n)]
def cut(rows, count=1000, **kw):
    def edit(r):
        r["detail"].update(count=count, pages=10, complete=False, result_rows_cut=True, rows_shown=len(rows), prs=rows); r["detail"].update(kw)
    return edit
class Fix(unittest.TestCase):
    setUpClass = T.NewerMerged.__dict__["setUpClass"]; tearDownClass = T.NewerMerged.__dict__["tearDownClass"]
    row, go, not_checked = T.NewerMerged.row, T.NewerMerged.go, T.NewerMerged.not_checked
    def merged(self, n, title, **kw): return {(CLARK, n): dict(title=title, merged_at=iso(3000 - n), **kw)}
    def test_a_cut_clark_list_that_reaches_back_past_the_merge_time_is_checked_and_finds_the_newer_pr(self):
        # 300 rows shown of 1000, one row per hour: the last row is from 2026-11-18, before PR 6 was merged (2026-11-20 10:00)
        rows = window(3000, 300, merged={2990, 2980}); self.assertLess(rows[-1]["updated_at"], MINE)
        f = T.Fake({**T.prs(), **self.merged(2990, "Row 3: other"), **self.merged(2980, "Row 7: the later PR")}, edit_list=cut(rows))
        rec, miss = self.go(f, old=self.row()); self.assertIsNone(rec)
        self.assertEqual([m for m in miss if "newer merged PR" in m], ["done-check: a newer merged PR 2980 names row 7, the marker must be for the LAST merged PR (its row pr/gh_state must be that PR first)"], miss)
        self.assertEqual({c[c.index("--repo") + 1] for c in f.calls if "--repo" in c}, {CLARK})
    def test_a_cut_clark_list_with_only_unrelated_later_merges_does_not_block_the_marker(self):
        rows = window(3000, 300, merged={2990, 2980}); f = T.Fake({**T.prs(), **self.merged(2990, "Row 3: other"), **self.merged(2980, "Row 5: another")}, edit_list=cut(rows))
        rec, miss = self.go(f, old=self.row()); self.assertEqual(miss, [], miss); self.assertEqual(rec["read"], "APPROVE")
        self.assertEqual(sorted(c[2] for c in f.calls if c[:2] == ["pr", "get"]), ["2980", "2990"])   # only the PRs the list shows as merged after this one are read
    def test_a_bifrost_list_cut_at_400000_characters_is_checked_the_same_way(self):
        rows = window(3000, 300, merged={2990}); f = T.Fake({**T.prs(), (BF, 2990): dict(title="Row 7: later", merged_at=iso(10))}, edit_list=cut(rows, count=900, complete=True))
        rec, miss = self.go(f); self.assertIsNone(rec); self.assertTrue(any("newer merged PR 2990 names row 7" in m for m in miss), miss)
    def test_a_cut_list_that_does_not_reach_back_to_the_merge_time_is_not_checked(self):
        rows = window(3000, 30, merged={2990}); self.assertGreater(rows[-1]["updated_at"], MINE)   # the shown rows start after PR 6 was merged: an older gap is unseen
        for name, edit in {"too short": cut(rows), "bifrost too short": cut(rows, complete=True)}.items():
            with self.subTest(name):
                f = T.Fake({**T.prs(), (BF, 2990): dict(title="Row 7: later", merged_at=iso(10)), **self.merged(2990, "Row 7: later")}, edit_list=edit)
                for old in (self.row(), self.row("gh_state")):
                    rec, miss = self.go(f, old=old); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
                    self.assertTrue(any("is not complete (complete" in m and "result_rows_cut True" in m for m in miss), miss)
    def test_a_cut_list_of_a_shape_that_cannot_be_trusted_is_not_checked(self):
        good = window(3000, 300, merged={2990}); noupd = [dict(r) for r in good]; noupd[-1].pop("updated_at")
        cases = {"no updated_at on the last row": cut(noupd), "text updated_at": cut([dict(r, updated_at="yesterday") if i == 299 else r for i, r in enumerate(good)]),
                 "not newest first": cut(list(reversed(good))), "rows_shown differs": cut(good, rows_shown=299), "rows_shown missing": lambda r: (cut(good)(r), r["detail"].pop("rows_shown")),
                 "count below the rows shown": cut(good, count=10), "no rows": cut([]), "cut flag not a bool": cut(good, result_rows_cut="yes"), "count not a number": cut(good, count="1000")}
        for name, edit in cases.items():
            with self.subTest(name):
                f = T.Fake({**T.prs(), **self.merged(2990, "Row 3: x")}, edit_list=edit); rec, miss = self.go(f, old=self.row()); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
    def test_forty_nine_later_unrelated_merges_do_not_block_and_a_related_one_among_them_refuses(self):
        later = {(BF, 100 + i): dict(title="Row %d: unrelated" % (200 + i), merged_at="2026-11-2%dT1%d:00:00Z" % (1 + i // 10, i % 10)) for i in range(49)}
        f = T.Fake({**T.prs(), **later}); rec, miss = self.go(f); self.assertEqual(miss, [], miss); self.assertEqual(rec["read"], "APPROVE")
        self.assertEqual(len([c for c in f.calls if c[:2] == ["pr", "get"]]), 49)
        f = T.Fake({**T.prs(), **later, (BF, 160): dict(title="Row 7: related, merged last", merged_at="2026-11-29T10:00:00Z")}); rec, miss = self.go(f); self.assertIsNone(rec)
        self.assertEqual([m for m in miss if "newer merged PR" in m], ["done-check: a newer merged PR 160 names row 7, the marker must be for the LAST merged PR (its row pr/gh_state must be that PR first)"], miss)
        self.assertFalse(self.not_checked(miss), miss)
    def test_the_newer_merged_tests_run_against_the_live_base_and_the_live_base_test_is_not_skipped(self):
        for p in (T.FIX, T.LIVE): self.assertEqual(hashlib.sha256(open(p, "rb").read()).hexdigest(), LIVE_SHA, p)
        self.assertEqual(os.path.basename(T.FIX), "ledger_guard.live-01-12-41a07ef8.py")
        t = T.Apply.test_applies_and_reverses_on_the_live_base; self.assertFalse(getattr(t, "__unittest_skip__", False), getattr(t, "__unittest_skip_why__", ""))
class Sorted(unittest.TestCase):
    """The cut-list rule relies on the order of the shown rows: sorted by update time, newest first, 300 rows shown of up to 1000 (`op_pr_list_state` of dume_consumer.py, a tower file, not in this repo). The guard checks the order itself."""
    setUpClass = Fix.__dict__["setUpClass"]; tearDownClass = Fix.__dict__["tearDownClass"]; row, go, not_checked, merged = Fix.row, Fix.go, Fix.not_checked, Fix.merged
    def run_with(self, rows):
        f = T.Fake({**T.prs(), **self.merged(2990, "Row 7: later")}, edit_list=cut(rows)); return self.go(f, old=self.row())
    def test_rows_that_are_not_sorted_newest_first_are_not_checked(self):
        good = window(3000, 300, merged={2990}); swapped = list(good); swapped[5], swapped[6] = swapped[6], swapped[5]
        bumped = [dict(r) for r in good]; bumped[100]["updated_at"] = iso(0)   # one row from the middle is newer than the rows before it
        older_first = good[:1] + good[1:][::-1][:0] + sorted(good[1:], key=lambda r: r["updated_at"])
        for name, rows in {"two rows swapped": swapped, "one row newer than its predecessors": bumped, "older rows first": older_first}.items():
            with self.subTest(name):
                rec, miss = self.run_with(rows); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss); self.assertFalse(any("newer merged PR 2990" in m for m in miss), miss)
    def test_missing_or_non_text_update_times_are_not_checked(self):
        good = window(3000, 300, merged={2990})
        for name, bad in {"missing": None, "none": None, "a number": 5, "empty": "", "no time part": "2026-11-18"}.items():
            rows = [dict(r) for r in good]
            if name == "missing": rows[150].pop("updated_at")
            else: rows[150]["updated_at"] = bad
            with self.subTest(name): rec, miss = self.run_with(rows); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss)
    def test_the_oldest_shown_row_at_the_merge_time_is_accepted_and_one_second_later_is_not(self):
        def rows(last):
            end = datetime.datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ")   # row i is updated (299 - i) hours after the oldest one
            return [dict(r, updated_at=(end + datetime.timedelta(hours=299 - i)).strftime("%Y-%m-%dT%H:%M:%SZ")) for i, r in enumerate(window(3000, 300, merged={2990}))]
        later = (datetime.datetime.strptime(MINE, "%Y-%m-%dT%H:%M:%SZ") + datetime.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"); earlier = (datetime.datetime.strptime(MINE, "%Y-%m-%dT%H:%M:%SZ") - datetime.timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for last in (MINE, earlier):
            with self.subTest(last): rec, miss = self.run_with(rows(last)); self.assertIsNone(rec); self.assertTrue(any("newer merged PR 2990 names row 7" in m for m in miss), miss)
        with self.subTest(later): rec, miss = self.run_with(rows(later)); self.assertIsNone(rec); self.assertTrue(self.not_checked(miss), miss); self.assertFalse(any("newer merged PR 2990" in m for m in miss), miss)
if __name__ == "__main__": unittest.main()
