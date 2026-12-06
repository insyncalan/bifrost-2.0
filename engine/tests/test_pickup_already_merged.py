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
FIVE = "## Five items\nSize: S\nSplit: %s\nRisk: none\nTest cases:\n1. it works | test: engine/tests/test_x.py::test_a\n"


def facts(**more):
    f = {"ticket": "1456", "head": HEAD, "pickup": {"by": "Alan", "actor": "alan", "time": "06-12-2026 19:55", "pr": None}, "queue_top": "1456",
         "depends_on": [{"ticket": "1700", "merged": True}], "files": ["engine/bifrost/a.py"], "busy": [],
         "claim": {"owners": ["cap"]}, "five_hash": {"now": "h1", "ready": "h1"},
         "lint": {"pass": True, "codes": []}, "stamp": "current", "tests": ["test_a"], "already_on_main": []}
    return dict(f, **more)


class Src:
    def __init__(self, docs, states):
        self.docs, self.states, self.calls = docs, states, []

    def rows(self):
        return {t: {"stage": 1, "stage_numbering": 2} for t in self.docs}

    def doc(self, t):
        return self.docs.get(t)

    def main_sha(self, checkout):
        return "d" * 40

    def main_file(self, checkout, path):
        return "absent", None

    def pr_list(self, repo):
        return {"complete": True, "prs": []}

    def pr_diff(self, repo, n):
        return None

    def pr_state(self, repo, n):
        self.calls.append((repo, n))
        return self.states.get((repo, n))


def entry(body, comments, states, title="Row 1456 thing"):
    src = Src({"1456": {"title": title, "body": body, "comments": [{"body": c} for c in comments]}}, states)
    out, notes = pi.build(["1456"], {}, src, {"bifrost": "/x", "clark": "/x"})
    return out["merged-prs"]["1456"], notes, src


def reason(got):
    return [x["why"] for x in got["failing"] if x["check"] == "work_on_main"]


class AlreadyMerged(unittest.TestCase):
    def test_a_row_with_a_merged_pr_is_skipped_with_the_reason(self):
        ent, notes, src = entry("Done in PR #2655 and https://github.com/insyncalan/clark/pull/2656 (see #99).\n" + FIVE % "none", [],
                                {("code", 2655): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z"}, ("code", 2656): {"state": "merged", "merged_at": "2026-11-30T11:12:00Z"}})
        self.assertEqual(ent, {"prs": [{"pr": 2655, "repo": "code", "state": "merged", "date": "2026-11-30"}, {"pr": 2656, "repo": "code", "state": "merged", "date": "2026-11-30"}], "done_check": False, "split": False})
        self.assertNotIn(("code", 99), src.calls)      # a bare #N is not a PR
        got = e.entry_check(facts(work_on_main=ent))
        self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
        self.assertEqual(reason(got), ["work already on main: PR #2656 merged 2026-11-30"])

    def test_a_row_with_no_merged_pr_is_still_picked(self):
        ent, notes, _ = entry("PR #7 is in progress.\n" + FIVE % "none", [], {("code", 7): {"state": "open", "merged_at": None}})
        self.assertEqual(ent["prs"], [{"pr": 7, "repo": "code", "state": "open", "date": None}])
        self.assertEqual(notes, [])
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")
        none_cited, _n, _s = entry("Nothing cited.\n" + FIVE % "none", [], {})
        self.assertEqual(e.entry_check(facts(work_on_main=none_cited))["result"], "pass")

    def test_a_row_with_a_done_check_is_skipped(self):
        for line in ("APPROVE-DONECHECK aaaaaaaa by Romanoff", "DONE-CHECK 1456 all five met COMPLETE"):
            ent, _n, _s = entry("No PR cited.\n" + FIVE % "none", ["chatter", line], {})
            self.assertTrue(ent["done_check"], line)
            got = e.entry_check(facts(work_on_main=ent))
            self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
            self.assertEqual(reason(got), ["work already on main: done-check on the issue"])

    def test_a_partly_built_split_row_is_still_picked(self):
        ent, _n, _s = entry("PR #2700 and PR #2702.\n" + FIVE % "3 parts, built one after the other", ["APPROVE-DONECHECK aaaaaaaa by X"],
                            {("code", 2700): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z"}, ("code", 2702): {"state": "open", "merged_at": None}})
        self.assertTrue(ent["split"])
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")

    def test_an_unread_pr_state_is_not_checked_and_blocks(self):
        ent, notes, _ = entry("See PR #2655.\n" + FIVE % "none", [], {})
        self.assertEqual(ent["prs"], [{"pr": 2655, "repo": "code", "state": "not checked", "date": None}])
        self.assertIn("NOT CHECKED: PR state of #2655 not read", notes)
        got = e.entry_check(facts(work_on_main=ent))
        self.assertEqual((got["result"], got["reason"]), ("fail", "blocked"))
        self.assertEqual(reason(got), ["NOT CHECKED: PR state of #2655 not read"])
        self.assertEqual(reason(e.entry_check(facts(work_on_main=None))), ["not checked: PR state of the cited PRs not read"])


if __name__ == "__main__":
    unittest.main()
