"""gh_facts: the pure mapper from recorded Dum-E READ results to the facts dict (fixtures, no network, no clock, no file)."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import gh_facts, gh_state_writer, merge_event  # noqa: E402

H = "a" * 40
M = "b" * 40
AT = "2026-12-01T10:00:00Z"
PR = {"status": "done", "detail": {"number": 7, "title": "Row 1881: collector", "state": "closed", "merged": True, "merged_at": "2026-12-01T09:00:00Z", "merge_commit_sha": M,
                                    "mergeable_state": "clean", "user": {"login": "author1"}, "merged_by": {"login": "mergerbot"}, "head": {"sha": H}, "base": {"repo": {"full_name": "insyncalan/clark"}}}}
CHECKS = {"status": "done", "detail": {"check_runs": [
    {"name": "Tests passed", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:00:00Z"},
    {"name": "Scan", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:01:00Z"},
    {"name": "argos", "status": "in_progress", "conclusion": None, "started_at": "2026-12-01T08:02:00Z"}], "statuses": [{"context": "argos", "state": "success", "updated_at": "2026-12-01T08:03:00Z"}]}}
COMMENTS = {"status": "done", "detail": {"comments": [
    {"body": "READ 7 %s APPROVE (reader1, ok)" % H[:8], "created_at": "2026-12-01T08:30:00Z"},
    {"body": "just talk", "created_at": "2026-12-01T08:31:00Z"},
    {"body": "READ 8 %s APPROVE (reader1)" % H[:8], "created_at": "2026-12-01T08:32:00Z"}]}}
LIMITED = {"status": "queued", "detail": {"error": "rate limit"}}


class Map(unittest.TestCase):
    def test_ap1_fixtures_map_to_the_facts_shape(self):
        f = gh_facts.facts_of(PR, CHECKS, COMMENTS, AT)
        self.assertEqual((f["ticket"], f["pr"], f["head_sha"], f["head8"], f["read_at"], f["merge_state"], f["pr_author"], f["pr_state"]), ("1881", 7, H, H[:8], AT, "CLEAN", "author1", "merged"))
        self.assertEqual(f["checks"]["runs"][0], ["Tests passed", "success", "2026-12-01T08:00:00Z"])
        self.assertEqual(f["checks"]["runs"][2][1], "in_progress")
        self.assertEqual(f["checks"]["statuses"], [["argos", "success", "2026-12-01T08:03:00Z"]])
        self.assertEqual(len(f["reads"]), 1)          # only the READ line of THIS PR
        self.assertEqual(f["merge"], {"pr": 7, "sha": M, "merged_by": "mergerbot", "ts": 1796115600, "ticket": "1881"})
        self.assertEqual(f["approvals"], {"pr": 7, "sha": H, "tests": "pass", "scan": "pass", "read_approve_head": "APPROVE"})
        self.assertEqual(f["not_checked"], [])
        self.assertNotIn("repo", f)

    def test_ap1_consumers_take_the_shape(self):
        f = gh_facts.facts_of(PR, CHECKS, COMMENTS, AT)
        g, notes = gh_state_writer.gh_state_patch({"pr": 7}, f["gh_state"])
        self.assertEqual((g["pr_state"], g["merge_sha"], g["head_sha"], notes), ("merged", M, H, []))
        ap = merge_event.approvals_of(f)
        self.assertEqual((ap["tests"], ap["read_approve_head"], ap["done_check"]), ("pass", "APPROVE", merge_event.NOT_CHECKED))
        self.assertEqual(merge_event.ticket_of({}, f), "1881")
        self.assertIsNone(merge_event._ev_problem(dict(f["merge"], title=None)))

    def test_ap1_open_pr_has_no_merge_and_bifrost_repo_is_named(self):
        pr = copy.deepcopy(PR)
        pr["detail"].update(merged=False, merged_at=None, merge_commit_sha=None, state="open")
        pr["detail"]["base"]["repo"]["full_name"] = gh_state_writer.BIFROST_REPO
        f = gh_facts.facts_of(pr, CHECKS, COMMENTS, AT)
        self.assertEqual((f["pr_state"], f["repo"], "merge" in f, f["gh_state"]["merged_at"]), ("open", gh_state_writer.BIFROST_REPO, False, None))

    def test_ap3_rate_limited_reads_are_not_checked_never_a_pass(self):
        f = gh_facts.facts_of(PR, LIMITED, LIMITED, AT)
        self.assertEqual((f["checks"], f["reads"]), (gh_facts.NC, gh_facts.NC))
        self.assertEqual((f["approvals"]["tests"], f["approvals"]["scan"], f["approvals"]["read_approve_head"]), (gh_facts.NC,) * 3)
        self.assertIn("checks", f["not_checked"])
        self.assertIn("reads", f["not_checked"])
        self.assertIsNone(f["gh_state"]["checks"])      # nothing a writer could record as a run
        for st in ("queued", "failed", "pending", "dry_run"):      # a full-looking detail with a status that is not done: still not read
            g = gh_facts.facts_of(dict(PR, status=st), dict(CHECKS, status=st), dict(COMMENTS, status=st), AT)
            self.assertIsNone(g)
            g = gh_facts.facts_of(PR, dict(CHECKS, status=st), dict(COMMENTS, status=st), AT)
            self.assertEqual((g["checks"], g["reads"]), (gh_facts.NC, gh_facts.NC))
        for bad in (None, {"status": "failed"}, {"status": "done", "detail": "text"}, {"status": "done", "detail": {"check_runs": "x"}}):
            g = gh_facts.facts_of(PR, bad, bad, AT)
            self.assertEqual((g["checks"], g["reads"]), (gh_facts.NC, gh_facts.NC))

    def test_ap3_pr_not_read_gives_no_facts(self):
        for bad in (LIMITED, None, {"status": "failed"}, {"status": "done", "detail": {"number": 7, "head": {"sha": "short"}}}):
            self.assertIsNone(gh_facts.facts_of(bad, CHECKS, COMMENTS, AT))

    def test_no_row_in_title_is_not_checked_and_a_self_read_is_not_an_approval(self):
        pr = copy.deepcopy(PR)
        pr["detail"]["title"] = "Fix things"
        self.assertEqual(gh_facts.facts_of(pr, CHECKS, COMMENTS, AT)["ticket"], gh_facts.NC)
        self.assertNotIn("merge", gh_facts.facts_of(pr, CHECKS, COMMENTS, AT))
        pr2 = copy.deepcopy(PR)
        pr2["detail"]["user"]["login"] = "reader1"
        self.assertEqual(gh_facts.facts_of(pr2, CHECKS, COMMENTS, AT)["approvals"]["read_approve_head"], gh_facts.NC)

    def test_changes_beats_approve_and_a_failed_check_is_not_a_pass(self):
        cm = copy.deepcopy(COMMENTS)
        cm["detail"]["comments"].append({"body": "READ 7 %s CHANGES (reader2)" % H[:8], "created_at": "2026-12-01T08:40:00Z"})
        ck = copy.deepcopy(CHECKS)
        ck["detail"]["check_runs"][0]["conclusion"] = "failure"
        f = gh_facts.facts_of(PR, ck, cm, AT)
        self.assertEqual((f["approvals"]["read_approve_head"], f["approvals"]["tests"]), ("CHANGES", "fail"))

    def test_pages_sign_or_page_sized_list_is_not_checked_never_complete(self):
        for extra in ({"next": "u"}, {"next_page": 2}, {"page": 1}, {"truncated": True}, {"has_more": True}, {"incomplete_results": True}, {"total_count": 99}):
            ck = copy.deepcopy(CHECKS)
            ck["detail"].update(extra)
            self.assertEqual(gh_facts.facts_of(PR, ck, COMMENTS, AT)["checks"], gh_facts.NC, extra)
            cm = copy.deepcopy(COMMENTS)
            cm["detail"].update(extra)
            self.assertEqual(gh_facts.facts_of(PR, CHECKS, cm, AT)["reads"], gh_facts.NC, extra)
        top = dict(CHECKS, next_page=2)      # marker on the result, not the detail
        self.assertEqual(gh_facts.facts_of(PR, top, COMMENTS, AT)["checks"], gh_facts.NC)
        for n in (30, 100):
            lst = {"status": "done", "detail": [{"body": "x", "created_at": AT}] * n}
            self.assertEqual(gh_facts.facts_of(PR, CHECKS, lst, AT)["reads"], gh_facts.NC, n)
        ok = {"status": "done", "detail": [{"body": "x", "created_at": AT}] * 29}
        self.assertEqual(gh_facts.facts_of(PR, CHECKS, ok, AT)["reads"], [])
        self.assertEqual(gh_facts.facts_of(PR, dict(CHECKS, next=None), COMMENTS, AT)["checks"]["runs"][0][0], "Tests passed")

    def test_pure_inputs_unchanged(self):
        a = copy.deepcopy((PR, CHECKS, COMMENTS))
        gh_facts.facts_of(PR, CHECKS, COMMENTS, AT)
        self.assertEqual(a, (PR, CHECKS, COMMENTS))


if __name__ == "__main__":
    unittest.main()
