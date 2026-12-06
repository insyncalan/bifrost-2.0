"""clark-plan #2125: the pickup entry check skips a row whose work is already on main (a cited PR is merged, or the done-check is on the issue); a split row stays pickable; an unread PR state is NOT CHECKED and blocks.
Two layers: tools/pickup_inputs.build() makes the merged-prs entry from fake readers, and bifrost.entry_check decides on it. Nothing real is read.
LIMIT: the live Dum-E pr.get reply fields are NOT CHECKED here; the live reader reads merged / state / merged_at defensively."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402
from bifrost import entry_check as e  # noqa: E402

HEAD = "a" * 40
U = "https://github.com/insyncalan/clark/pull/"
FIVE = "## Five items\nSize: S\nSplit: %s\nRisk: none\nTest cases:\n1. it works | test: engine/tests/test_x.py::test_a\n"


def facts(**more):
    f = {"ticket": "1456", "head": HEAD, "pickup": {"by": "Alan", "actor": "alan", "time": "06-12-2026 19:55", "pr": None}, "queue_top": "1456",
         "depends_on": [{"ticket": "1700", "merged": True}], "files": ["engine/bifrost/a.py"], "busy": [],
         "claim": {"owners": ["cap"]}, "five_hash": {"now": "h1", "ready": "h1"},
         "lint": {"pass": True, "codes": []}, "stamp": "current", "tests": ["test_a"], "already_on_main": []}
    return dict(f, **more)


class Src:
    def __init__(self, docs, states, prs=(), complete=True):
        self.docs, self.states, self.calls, self.prs, self.complete = docs, states, [], list(prs), complete

    def rows(self):
        return {t: {"stage": 1, "stage_numbering": 2} for t in self.docs}

    def doc(self, t):
        return self.docs.get(t)

    def main_sha(self, checkout):
        return "d" * 40

    def main_file(self, checkout, path):
        return "absent", None

    def pr_list(self, repo):
        return {"complete": self.complete, "prs": list(self.prs)}

    def pr_diff(self, repo, n):
        return None

    def pr_state(self, repo, n):
        self.calls.append((repo, n))
        return self.states.get((repo, n))


def entry(body, comments, states, title="Row 1456 thing", prs=(), complete=True):
    src = Src({"1456": {"title": title, "body": body, "comments": [{"body": c} for c in comments]}}, states, prs, complete)
    out, notes = pi.build(["1456"], {}, src, {"bifrost": "/x", "clark": "/x"})
    return out["merged-prs"]["1456"], notes, src


def reason(got):
    return [x["why"] for x in got["failing"] if x["check"] == "work_on_main"]


class AlreadyMerged(unittest.TestCase):
    def test_a_row_with_a_merged_pr_is_skipped_with_the_reason(self):
        ent, notes, src = entry("Done in %s2655 and %s2656 (see #99 and PR #5).\n" % (U, U) + FIVE % "none", [],
                                {("code", 2655): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "row-1456", "title": "x"}, ("code", 2656): {"state": "merged", "merged_at": "2026-11-30T11:12:00Z", "head": "b", "title": "Row 1456: it"}})
        self.assertEqual(ent, {"prs": [{"pr": 2655, "repo": "code", "state": "merged", "date": "2026-11-30"}, {"pr": 2656, "repo": "code", "state": "merged", "date": "2026-11-30"}], "done_check": False, "split": False, "open_branch_pr": None})
        self.assertEqual(src.calls, [("code", 2655), ("code", 2656)])      # a bare #N or `PR N` is not a PR
        got = e.entry_check(facts(work_on_main=ent))
        self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
        self.assertEqual(reason(got), ["work already on main: PR #2656 merged 2026-11-30"])

    def test_a_row_with_no_merged_pr_is_still_picked(self):
        ent, notes, _ = entry("%s7 is in progress.\n" % U + FIVE % "none", [], {("code", 7): {"state": "open", "merged_at": None, "head": "row-1456", "title": "t"}})
        self.assertEqual(ent["prs"], [{"pr": 7, "repo": "code", "state": "open", "date": None}])
        self.assertEqual(notes, [])
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")
        none_cited, _n, _s = entry("Nothing cited.\n" + FIVE % "none", [], {})
        self.assertEqual(e.entry_check(facts(work_on_main=none_cited))["result"], "pass")

    def test_a_row_with_a_done_check_is_skipped(self):
        for line in ("APPROVE-DONECHECK 1456 aaaaaaaa by Romanoff", "DONE-CHECK 1456 all five met COMPLETE"):
            ent, _n, _s = entry("No PR cited.\n" + FIVE % "none", ["chatter", line], {})
            self.assertTrue(ent["done_check"], line)
            got = e.entry_check(facts(work_on_main=ent))
            self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
            self.assertEqual(reason(got), ["work already on main: done-check on the issue"])

    def test_a_partly_built_split_row_is_still_picked(self):
        ent, _n, _s = entry("%s2700 and %s2702.\n" % (U, U) + FIVE % "3 parts, built one after the other", ["APPROVE-DONECHECK 1456 by X"],
                            {("code", 2700): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "row-1456", "title": "t"}, ("code", 2702): {"state": "open", "merged_at": None, "head": "row-1456", "title": "t"}})
        self.assertTrue(ent["split"])
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")

    def test_an_unread_pr_state_is_not_checked_and_blocks(self):
        ent, notes, _ = entry("See %s2655.\n" % U + FIVE % "none", [], {})
        self.assertEqual(ent["prs"], [{"pr": 2655, "repo": "code", "state": "not checked", "date": None}])
        self.assertIn("NOT CHECKED: PR state of #2655 not read", notes)
        got = e.entry_check(facts(work_on_main=ent))
        self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
        self.assertEqual(reason(got), ["NOT CHECKED: PR state of #2655 not read"])
        self.assertEqual(reason(e.entry_check(facts(work_on_main=None))), ["not checked: PR state of the cited PRs not read"])

    def test_a_bare_pr_number_in_the_text_is_not_a_pr(self):      # Hawkeye 1 and 3: "Part PR 1 of 3" read PR 1; a bare PR N is read in a guessed repo
        ent, notes, src = entry("Part PR 1 of 3 is open; see PR #2655 and pull request #8.\n" + FIVE % "none", [], {("code", 1): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "row-1456", "title": "t"}})
        self.assertEqual((ent["prs"], src.calls, notes), ([], [], []))
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")

    def test_a_cited_pr_that_is_not_this_rows_never_counts(self):      # Hawkeye 2: "see <url> (the plan this depends on)" that is merged must not skip the row
        other = {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "row-1500", "title": "Row 1500: the plan"}
        ent, notes, src = entry("See %s2655 (the plan this depends on).\n" % U + FIVE % "none", [], {("code", 2655): other})
        self.assertEqual((ent["prs"], notes), ([], []))
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")
        row1456 = {"state": "merged", "merged_at": "2026-12-01T08:22:00Z", "head": "x", "title": "Row 14560: other"}      # 1456 is not 14560
        ent, _n, _s = entry("See %s2655.\n" % U + FIVE % "none", [], {("code", 2655): row1456})
        self.assertEqual(ent["prs"], [])
        ent, _n, _s = entry("See %s2655.\n" % U + FIVE % "none", [], {("code", 2655): dict(other, head="row-1456")})
        self.assertEqual([x["pr"] for x in ent["prs"]], [2655])

    def test_a_pr_with_no_branch_and_no_title_read_is_not_checked(self):
        ent, notes, _ = entry("See %s2655.\n" % U + FIVE % "none", [], {("code", 2655): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z"}})
        self.assertEqual(ent["prs"][0]["state"], "not checked")
        self.assertIn("NOT CHECKED: PR state of #2655 not read", notes)

    def test_an_approve_donecheck_line_must_name_the_ticket(self):      # Hawkeye 4: a pasted line of another row must not skip this row
        for line in ("APPROVE-DONECHECK aaaaaaaa by Romanoff", "APPROVE-DONECHECK 1457 by Romanoff", "APPROVE-DONECHECK 14560 x", "APPROVE-DONECHECK #14561"):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [line], {})
            self.assertFalse(ent["done_check"], line)
        ent, _n, _s = entry("None.\n" + FIVE % "none", ["APPROVE-DONECHECK 1456 by Romanoff"], {})
        self.assertTrue(ent["done_check"])

    def test_an_open_pr_with_head_row_n_skips_the_row_instead_of_a_ref_conflict(self):      # Jarvis 21:12: seen live for row 2121 (branch row-2121 holds Cap's open PR)
        pr = {"number": 987, "title": "Row 1456: it", "head": {"ref": "row-1456"}, "files": ["a.py"]}
        ent, _n, _s = entry("None.\n" + FIVE % "none", [], {}, prs=[pr])
        self.assertEqual(ent["open_branch_pr"], 987)
        got = e.entry_check(facts(work_on_main=ent))
        self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
        self.assertEqual(reason(got), ["branch row-1456 holds an open PR / the work is already a PR (#987)"])
        ent, _n, _s = entry("None.\n" + FIVE % "3 parts", [], {}, prs=[pr])      # a split row too: the branch would conflict anyway
        self.assertEqual(reason(e.entry_check(facts(work_on_main=ent))), ["branch row-1456 holds an open PR / the work is already a PR (#987)"])

    def test_no_open_pr_on_branch_row_n_is_unchanged(self):
        for prs in ([], [{"number": 5, "title": "Row 1456: it", "head": {"ref": "fix-x"}, "files": []}], [{"number": 6, "title": "x", "head": {"ref": "row-1457"}, "files": []}]):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [], {}, prs=prs)
            self.assertIsNone(ent["open_branch_pr"], prs)
            self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")
        ent, _n, _s = entry("None.\n" + FIVE % "none", [], {}, prs=[{"number": 7, "head": {"ref": "row-1456"}, "files": []}], complete=False)
        self.assertNotIn("open_branch_pr", ent)      # the open PR list was not read whole: no key, the check is not run (NOT CHECKED stays in the notes)
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")


if __name__ == "__main__":
    unittest.main()
