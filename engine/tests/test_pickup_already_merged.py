"""clark-plan #2125: the pickup entry check skips a row whose work is already on main (a cited PR is merged, or the done-check is on the issue); a split row stays pickable; an unread PR state is NOT CHECKED and blocks.
Two layers: tools/pickup_inputs.build() makes the merged-prs entry from fake readers, and bifrost.entry_check decides on it. Nothing real is read.
LIMIT: the live Dum-E pr.get reply fields are NOT CHECKED here; the live reader reads merged / state / merged_at defensively."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402
import pickup_path as pp  # noqa: E402
from bifrost import entry_check as e  # noqa: E402

HEAD = "a" * 40
U = "https://github.com/insyncalan/clark/pull/"
FIVE = "## Five items\nSize: S\nSplit: %s\nRisk: none\nTest cases:\n1. it works | test: engine/tests/test_x.py::test_a\n"


def facts(**more):
    f = {"ticket": "1456", "head": HEAD, "pickup": {"by": "Alan", "actor": "alan", "time": "06-12-2026 19:55", "pr": None}, "queue_top": "1456",
         "depends_on": [{"ticket": "1700", "merged": True}], "files": ["engine/bifrost/a.py"], "busy": [],
         "claim": {"owners": ["builder"]}, "five_hash": {"now": "h1", "ready": "h1"},
         "lint": {"pass": True, "codes": []}, "stamp": "current", "tests": ["test_a"], "already_on_main": []}
    return dict(f, **more)


EMPTY_KV = {"rows": {}, "top": None, "passed": (), "failed": ()}      # row 2336 slice 5: gather needs the KV rows (the SQLite path is gone); these two checks read only the inputs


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
    src = Src({"1456": {"title": title, "body": "Repo: clark\n" + body, "comments": [{"body": c} for c in comments]}}, states, prs, complete)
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
        for line in ("APPROVE-DONECHECK 1456 aaaaaaaa by pm", "DONE-CHECK 1456 all five met COMPLETE"):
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

    def test_a_bare_pr_number_in_the_text_is_not_a_pr(self):      # reader item 1 and 3: "Part PR 1 of 3" read PR 1; a bare PR N is read in a guessed repo
        ent, notes, src = entry("Part PR 1 of 3 is open; see PR #2655 and pull request #8.\n" + FIVE % "none", [], {("code", 1): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "row-1456", "title": "t"}})
        self.assertEqual((ent["prs"], src.calls, notes), ([], [], []))
        self.assertEqual(e.entry_check(facts(work_on_main=ent))["result"], "pass")

    def test_a_cited_pr_that_is_not_this_rows_never_counts(self):      # reader item 2: "see <url> (the plan this builds on)" that is merged must not skip the row
        other = {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "row-1500", "title": "Row 1500: the plan"}
        ent, notes, src = entry("See %s2655 (the plan this builds on).\n" % U + FIVE % "none", [], {("code", 2655): other})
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

    def test_an_approve_donecheck_line_must_name_the_ticket(self):      # reader item 4: a pasted line of another row must not skip this row
        for line in ("APPROVE-DONECHECK aaaaaaaa by pm", "APPROVE-DONECHECK 1457 by pm", "APPROVE-DONECHECK 14560 x", "APPROVE-DONECHECK #14561"):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [line], {})
            self.assertFalse(ent["done_check"], line)
        ent, _n, _s = entry("None.\n" + FIVE % "none", ["APPROVE-DONECHECK 1456 by pm"], {})
        self.assertTrue(ent["done_check"])

    def test_an_open_pr_with_head_row_n_skips_the_row_instead_of_a_ref_conflict(self):      # seen live for row 2121 (branch row-2121 holds the builder's open PR)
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

    # review round: hostile strings, one test per numbered change request

    def test_review1_a_not_complete_done_check_line_is_not_a_done_check(self):
        for line in ("DONE-CHECK 1456 NOT COMPLETE", "DONE-CHECK 1456 x not COMPLETE", "DONE-CHECK 1456 Not COMPLETE", "DONE-CHECK 1456 INCOMPLETE", "DONE-CHECK 1456 never COMPLETE", "DONE-CHECK 1456 isn't COMPLETE", "DONE-CHECK 1456 cannot be COMPLETE", "DONE-CHECK 14560 all met COMPLETE", "DONE-CHECK 1456.5 COMPLETE"):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [line], {})
            self.assertFalse(ent["done_check"], line)
        for line in ("DONE-CHECK 1456 COMPLETE", "DONE-CHECK 1456 all five met COMPLETE  "):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [line], {})
            self.assertTrue(ent["done_check"], line)

    def test_review2_an_approve_donecheck_line_with_a_dotted_id_does_not_name_the_ticket(self):
        for line in ("APPROVE-DONECHECK v1.1456 ok", "APPROVE-DONECHECK 1456.5 ok", "APPROVE-DONECHECK 1456.5.1 ok", "APPROVE-DONECHECK 1456-x", "APPROVE-DONECHECK 2118 not 1456", "APPROVE-DONECHECK 1456.", "APPROVE-DONECHECK done for 1456. Thanks"):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [line], {})
            self.assertFalse(ent["done_check"], line)
        for line in ("APPROVE-DONECHECK 1456 ok", "APPROVE-DONECHECK 1456"):
            ent, _n, _s = entry("None.\n" + FIVE % "none", [line], {})
            self.assertTrue(ent["done_check"], line)

    def test_review3_a_dotted_or_reverted_title_is_not_this_rows_pr(self):
        for title in ("Row 1456.5 follow up", "Revert Row 1456", "Reverts Row 1456", "Reverting Row 1456", 'revert "Row 1456: it"', "clark-plan #1456.5", "Row 14560"):
            ent, _n, _s = entry("See %s2655.\n" % U + FIVE % "none", [], {("code", 2655): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "x", "title": title}})
            self.assertEqual(ent["prs"], [], title)
        for title in ("Row 1456: x", "Row 1456 x", "clark-plan #1456 x", "Row 1456."):
            ent, _n, _s = entry("See %s2655.\n" % U + FIVE % "none", [], {("code", 2655): {"state": "merged", "merged_at": "2026-11-30T08:22:00Z", "head": "x", "title": title}})
            self.assertEqual([x["pr"] for x in ent["prs"]], [2655], title)

    def test_review4a_a_mixed_str_and_int_pr_is_not_checked_not_a_type_error(self):
        w = {"prs": [{"pr": 5, "repo": "code", "state": "merged", "date": "2026-11-30"}, {"pr": "6", "repo": "code", "state": "merged", "date": "2026-11-30"}], "done_check": False, "split": False}
        self.assertEqual(reason(e.entry_check(facts(work_on_main=w))), ["not checked: a cited PR number is not a number"])

    def test_review4b_a_wrong_type_is_not_checked_not_ignored(self):
        base = {"prs": [], "done_check": False, "split": False, "open_branch_pr": None}
        for key, val in (("open_branch_pr", "12"), ("done_check", "true"), ("split", "false"), ("open_branch_pr", True), ("done_check", 1)):
            got = e.entry_check(facts(work_on_main=dict(base, **{key: val})))
            self.assertEqual((got["result"], reason(got)), ("fail", ["not checked: wrong type for %s in the merged-prs entry" % key]), (key, val))
        self.assertEqual(e.entry_check(facts(work_on_main=dict(base, open_branch_pr=12)))["result"], "fail")      # a real int is a real answer, not a type error
        self.assertEqual(e.entry_check(facts(work_on_main=base))["result"], "pass")

    def test_review4c_a_merged_prs_file_that_is_not_a_dict_is_not_checked(self):
        with tempfile.TemporaryDirectory() as d:
            for text in ("[]", "null", '"x"'):
                path = os.path.join(d, "m.json")
                with open(path, "w") as fh:
                    fh.write(text)
                data = {"merged_prs": pp._load({"merged_prs": path}, "merged_prs"), "ready_hash": {"1456": "h"}}
                facts_ = pp.gather(None, "1456", HEAD, {"by": "Alan"}, data, kv=EMPTY_KV, _row=True)
                self.assertIn("work_on_main", facts_, text)
                self.assertEqual(reason(e.entry_check(dict(facts(), **{"work_on_main": facts_["work_on_main"]}))), ["not checked: PR state of the cited PRs not read"], text)
        self.assertNotIn("work_on_main", pp.gather(None, "1456", HEAD, {"by": "Alan"}, {"ready_hash": {"1456": "h"}}, kv=EMPTY_KV, _row=True))      # not given: the check is not run

    def test_review5_cited_urls_are_capped_and_split_none_is_not_a_split(self):
        urls = " ".join("%s%d" % (U, 3000 + i) for i in range(5000))
        ent, notes, src = entry(urls + "\n" + FIVE % "none", [], {})
        self.assertEqual(len(src.calls), pi.MAX_CITED)
        self.assertIn("NOT CHECKED: %d cited PRs not read (more than %d for ticket 1456)" % (5000 - pi.MAX_CITED, pi.MAX_CITED), notes)
        self.assertEqual(reason(e.entry_check(facts(work_on_main=ent)))[0][:30], "NOT CHECKED: PR state of #%d" % (3000 + pi.MAX_CITED))
        for text in ("none needed", "none", "one piece", "n/a", "No", "1 part"):
            ent, _n, _s = entry("None.\n" + FIVE % text, [], {})
            self.assertFalse(ent["split"], text)
        for text in ("3 parts, built one after the other", "2", "two pieces", "Two-piece"):
            ent, _n, _s = entry("None.\n" + FIVE % text, [], {})
            self.assertTrue(ent["split"], text)


    def test_review6_a_missing_or_none_flag_or_an_unknown_pr_state_is_not_checked(self):
        pr = {"pr": 5, "repo": "code", "state": "merged", "date": "2026-11-30"}
        for w in ({"prs": [], "split": False}, {"prs": [], "done_check": None, "split": False}, {"prs": [], "done_check": False}, {"prs": [], "done_check": False, "split": None}):
            got = e.entry_check(facts(work_on_main=w))
            self.assertEqual((got["result"], len(reason(got))), ("fail", 1), w)
            self.assertTrue(reason(got)[0].startswith("not checked: wrong type for"), w)
        for st in ("Merged", None, "MERGED", 3):
            got = e.entry_check(facts(work_on_main={"prs": [dict(pr, state=st)], "done_check": False, "split": False}))
            self.assertEqual(reason(got), ["NOT CHECKED: PR state of #5 not read"], st)
        self.assertEqual(reason(e.entry_check(facts(work_on_main={"prs": [pr], "done_check": False, "split": False}))), ["work already on main: PR #5 merged 2026-11-30"])


if __name__ == "__main__":
    unittest.main()
