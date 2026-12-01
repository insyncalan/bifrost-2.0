"""gh_facts: the pure mapper from recorded Dum-E READ results to the facts dict (fixtures, no network, no clock, no file)."""
import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bifrost import gh_facts, gh_state_writer, merge_event  # noqa: E402
from gh_facts_samples import REAL_PRGET, REAL_CHECKS, REAL_COMMENTS  # noqa: E402

H = "a" * 40
M = "b" * 40
AT = "2026-12-01T10:00:00Z"
PR = {"status": "done", "detail": {"pr": {"number": 7, "title": "Row 1881: collector", "state": "closed", "merged": True, "merged_at": "2026-12-01T09:00:00Z", "merge_commit_sha": M,
                                           "mergeable_state": "clean", "head_sha": H, "user": {"login": "login-old"}, "user_login": "login-a", "built_by": ["Built by: builder-a"], "merged_by": {"login": "mergerbot"}, "base": {"repo": {"full_name": "insyncalan/clark"}}}, "store": "pr.clark.7"}}
CHECKS = {"status": "done", "detail": {"sha": H, "check_total": 3, "pages": 1, "complete": True, "status_total": 1, "statuses_complete": True, "check_runs": [
    {"name": "Tests passed", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:00:00Z"},
    {"name": "Scan", "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:01:00Z"},
    {"name": "argos", "status": "in_progress", "conclusion": None, "started_at": "2026-12-01T08:02:00Z"}], "statuses": [{"context": "argos", "state": "success", "updated_at": "2026-12-01T08:03:00Z"}]}}
COMMENT_ITEMS = [
    {"body": "READ 7 %s APPROVE (reader1, ok)" % H[:8], "created_at": "2026-12-01T08:30:00Z"},
    {"body": "just talk", "created_at": "2026-12-01T08:31:00Z"},
    {"body": "READ 8 %s APPROVE (reader1)" % H[:8], "created_at": "2026-12-01T08:32:00Z"}]
COMMENTS = {"status": "done", "detail": {"issue": 7, "count": 3, "pages": 1, "complete": True, "store": "comments.clark.7", "last": COMMENT_ITEMS}}
# the OLD guessed layouts, used only to test the fallback (real flags absent)
OLD_CHECKS = {"status": "done", "detail": {k: v for k, v in CHECKS["detail"].items() if k in ("sha", "check_runs", "statuses")}}
OLD_COMMENTS = {"status": "done", "detail": {"comments": COMMENT_ITEMS}}
LIMITED = {"status": "queued", "detail": {"error": "rate limit"}}


class Map(unittest.TestCase):
    def test_ap1_fixtures_map_to_the_facts_shape(self):
        f = gh_facts.facts_of(PR, CHECKS, COMMENTS, AT)
        self.assertEqual((f["ticket"], f["pr"], f["head_sha"], f["head8"], f["read_at"], f["merge_state"], f["pr_author"], f["pr_state"]), ("1881", 7, H, H[:8], AT, "CLEAN", "builder-a", "merged"))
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
        pr["detail"]["pr"].update(merged=False, merged_at=None, merge_commit_sha=None, state="open")
        pr["detail"]["pr"]["base"]["repo"]["full_name"] = gh_state_writer.BIFROST_REPO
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
        pr["detail"]["pr"]["title"] = "Fix things"
        self.assertEqual(gh_facts.facts_of(pr, CHECKS, COMMENTS, AT)["ticket"], gh_facts.NC)
        self.assertNotIn("merge", gh_facts.facts_of(pr, CHECKS, COMMENTS, AT))
        pr2 = copy.deepcopy(PR)
        pr2["detail"]["pr"]["built_by"] = ["Built by: reader1"]
        self.assertEqual(gh_facts.facts_of(pr2, CHECKS, COMMENTS, AT)["approvals"]["read_approve_head"], gh_facts.NC)

    def test_changes_beats_approve_and_a_failed_check_is_not_a_pass(self):
        cm = copy.deepcopy(COMMENTS)
        cm["detail"]["last"].append({"body": "READ 7 %s CHANGES (reader2)" % H[:8], "created_at": "2026-12-01T08:40:00Z"})
        cm["detail"]["count"] = 4
        ck = copy.deepcopy(CHECKS)
        ck["detail"]["check_runs"][0]["conclusion"] = "failure"
        f = gh_facts.facts_of(PR, ck, cm, AT)
        self.assertEqual((f["approvals"]["read_approve_head"], f["approvals"]["tests"]), ("CHANGES", "fail"))

    def test_pages_sign_or_page_sized_list_is_not_checked_never_complete(self):
        for extra in ({"next": "u"}, {"next_page": 2}, {"page": 1}, {"truncated": True}, {"has_more": True}, {"incomplete_results": True}, {"total_count": 99}):
            ck = copy.deepcopy(OLD_CHECKS)
            ck["detail"].update(extra)
            self.assertEqual(gh_facts.facts_of(PR, ck, OLD_COMMENTS, AT)["checks"], gh_facts.NC, extra)
            cm = copy.deepcopy(OLD_COMMENTS)
            cm["detail"].update(extra)
            self.assertEqual(gh_facts.facts_of(PR, OLD_CHECKS, cm, AT)["reads"], gh_facts.NC, extra)
        top = dict(OLD_CHECKS, next_page=2)      # marker on the result, not the detail
        self.assertEqual(gh_facts.facts_of(PR, top, OLD_COMMENTS, AT)["checks"], gh_facts.NC)
        for n in (30, 100):
            lst = {"status": "done", "detail": [{"body": "x", "created_at": AT}] * n}
            self.assertEqual(gh_facts.facts_of(PR, OLD_CHECKS, lst, AT)["reads"], gh_facts.NC, n)
        ok = {"status": "done", "detail": [{"body": "x", "created_at": AT}] * 29}
        self.assertEqual(gh_facts.facts_of(PR, OLD_CHECKS, ok, AT)["reads"], [])
        self.assertEqual(gh_facts.facts_of(PR, dict(OLD_CHECKS, next=None), OLD_COMMENTS, AT)["checks"]["runs"][0][0], "Tests passed")

    def test_pure_inputs_unchanged(self):
        a = copy.deepcopy((PR, CHECKS, COMMENTS))
        gh_facts.facts_of(PR, CHECKS, COMMENTS, AT)
        self.assertEqual(a, (PR, CHECKS, COMMENTS))


REAL_H = REAL_PRGET["detail"]["pr"]["head_sha"]


def named(ck, name, i=0):
    """a copy of the real checks sample with run i renamed to name"""
    ck = copy.deepcopy(ck)
    ck["detail"]["check_runs"][i]["name"] = name
    return ck


class RealLayout(unittest.TestCase):
    """row 1881 rework: the layouts of the REAL dume results (trimmed copies in gh_facts_samples.py)."""

    def test_real_pr_get_head_is_detail_pr_head_sha(self):
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, REAL_COMMENTS, AT)
        self.assertEqual((f["ticket"], f["pr"], f["head_sha"], f["pr_state"], f["merge_state"]), ("1743", 2722, REAL_H, "open", "BLOCKED"))
        self.assertNotIn("merge", f)          # open: merge_commit_sha is present in the payload but is not a merge
        self.assertIsNone(f["gh_state"]["merge_sha"])
        old = copy.deepcopy(REAL_PRGET)
        old["detail"]["pr"]["head"] = {"sha": REAL_H}
        del old["detail"]["pr"]["head_sha"]
        self.assertIsNone(gh_facts.facts_of(old, REAL_CHECKS, REAL_COMMENTS, AT))      # the old head.sha place is not read

    def test_real_merged_pr_takes_merge_sha_from_detail_pr(self):
        pr = copy.deepcopy(REAL_PRGET)
        pr["detail"]["pr"].update(merged=True, state="closed", merged_at="2026-12-01T09:00:00Z")
        f = gh_facts.facts_of(pr, REAL_CHECKS, REAL_COMMENTS, AT)
        self.assertEqual((f["pr_state"], f["gh_state"]["merge_sha"], f["gh_state"]["merged_at"]), ("merged", pr["detail"]["pr"]["merge_commit_sha"], "2026-12-01T09:00:00Z"))
        self.assertNotIn("merge", f)          # merged_by is not in the real payload: not collected, never guessed
        self.assertEqual(f["pr_author"], gh_facts.NC)

    def test_real_checks_complete_are_read_and_unfinished_runs_are_not_a_pass(self):
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, REAL_COMMENTS, AT)
        self.assertEqual([r[1] for r in f["checks"]["runs"]], ["skipped", "in_progress", "success"])
        self.assertEqual(f["checks"]["statuses"][0][:2], ["argos", "success"])
        self.assertNotIn("checks", f["not_checked"])
        ok = named(REAL_CHECKS, "Tests passed", 2)
        self.assertEqual(gh_facts.facts_of(REAL_PRGET, ok, REAL_COMMENTS, AT)["approvals"]["tests"], "pass")
        run = named(REAL_CHECKS, "Tests passed", 1)          # in_progress: not read for that name
        self.assertEqual(gh_facts.facts_of(REAL_PRGET, run, REAL_COMMENTS, AT)["approvals"]["tests"], gh_facts.NC)
        for st in ("queued", "in_progress"):          # a conclusion on a run that is not completed does not count either
            odd = named(REAL_CHECKS, "Scan", 2)
            odd["detail"]["check_runs"][2].update(status=st, conclusion="success")
            self.assertEqual(gh_facts.facts_of(REAL_PRGET, odd, REAL_COMMENTS, AT)["approvals"]["scan"], gh_facts.NC, st)

    def test_real_checks_not_shown_complete_are_not_checked(self):
        for key, val in (("complete", False), ("complete", None), ("statuses_complete", False), ("statuses_complete", "yes"), ("check_total", 4), ("check_total", None), ("check_total", True)):
            ck = copy.deepcopy(REAL_CHECKS)
            ck["detail"][key] = val
            f = gh_facts.facts_of(REAL_PRGET, ck, REAL_COMMENTS, AT)
            self.assertEqual((f["checks"], f["approvals"]["tests"]), (gh_facts.NC, gh_facts.NC), (key, val))
            self.assertIn("checks", f["not_checked"])
            self.assertIn("checks", f["not_checked_why"])
        ck = copy.deepcopy(REAL_CHECKS)
        del ck["detail"]["complete"]          # a real-layout read with one flag gone is not the old layout
        self.assertEqual(gh_facts.facts_of(REAL_PRGET, ck, REAL_COMMENTS, AT)["checks"], gh_facts.NC)

    def test_real_comments_last_vs_count(self):
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, REAL_COMMENTS, AT)
        self.assertEqual(f["reads"], [])
        self.assertNotIn("reads", f["not_checked"])
        part = copy.deepcopy(REAL_COMMENTS)
        part["detail"]["count"] = 4
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, part, AT)
        self.assertEqual((f["reads"], f["approvals"]["read_approve_head"]), (gh_facts.NC, gh_facts.NC))
        self.assertIn("reads", f["not_checked"])
        self.assertEqual(f["not_checked_why"]["reads"], "only the last 3 of 4 comments were read")
        for key, val in (("complete", False), ("count", None), ("count", "3")):
            cm = copy.deepcopy(REAL_COMMENTS)
            cm["detail"][key] = val
            self.assertEqual(gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, cm, AT)["reads"], gh_facts.NC, (key, val))

    def test_real_comments_total_smaller_than_read_is_not_checked(self):
        cm = copy.deepcopy(REAL_COMMENTS)
        cm["detail"]["count"] = 2          # 3 read, total says 2, complete True
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, cm, AT)
        self.assertEqual((f["reads"], f["approvals"]["read_approve_head"]), (gh_facts.NC, gh_facts.NC))
        self.assertEqual(f["not_checked_why"]["reads"], "3 comments were read but the total says 2")

    def test_real_comments_read_line_in_last_counts_for_the_head(self):
        cm = copy.deepcopy(REAL_COMMENTS)
        cm["detail"]["last"][0]["body"] = "READ 2722 %s APPROVE (reader1, ok)" % REAL_H[:8]
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, cm, AT)
        self.assertEqual((len(f["reads"]), f["approvals"]["read_approve_head"]), (1, "APPROVE"))

    def test_a_retracted_line_of_this_pr_is_kept_whole_and_other_prs_or_talk_are_not(self):
        cm = copy.deepcopy(REAL_COMMENTS)
        last = cm["detail"]["last"]
        keep = dict(last[0], body="READ 2722 %s RETRACTED (reader1, took it back)" % REAL_H[:8])
        last[0] = keep
        last[1] = dict(last[1], body="READ 2723 %s RETRACTED (reader1)" % REAL_H[:8])
        last[2] = dict(last[2], body="just talk RETRACTED")
        f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, cm, AT)
        self.assertEqual(f["reads"], [keep])


class Contradiction(unittest.TestCase):
    """row 1881 rework 2: real flags say complete AND a next/truncated marker is set = NOT CHECKED; sha of the checks must be the PR head; bare [] is no proof."""

    def test_complete_flag_plus_more_marker_is_not_checked_for_checks_comments_and_open_list(self):
        for extra in ({"next_page": 2}, {"truncated": True}):
            ck = copy.deepcopy(REAL_CHECKS)
            ck["detail"].update(extra)
            f = gh_facts.facts_of(REAL_PRGET, ck, REAL_COMMENTS, AT)
            self.assertEqual(f["checks"], gh_facts.NC, extra)
            self.assertEqual(f["not_checked_why"]["checks"], "the checks show more pages although they say complete")
            cm = copy.deepcopy(REAL_COMMENTS)
            cm["detail"].update(extra)
            f = gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, cm, AT)
            self.assertEqual((f["reads"], f["not_checked_why"]["reads"]), (gh_facts.NC, "the comments show more pages although they say complete"), extra)
            pl = {"status": "done", "detail": {"state": "open", "count": 1, "pages": 1, "complete": True, "result_rows_cut": False, "prs": [{"number": 1}]}}
            self.assertIsNone(gh_facts.pr_list_why(pl, pl["detail"]))
            pl["detail"].update(extra)
            self.assertEqual(gh_facts.pr_list_why(pl, pl["detail"]), "the open PR list shows more pages although it says complete", extra)
        top = dict(copy.deepcopy(REAL_CHECKS), next_page=2)      # marker on the result
        self.assertEqual(gh_facts.facts_of(REAL_PRGET, top, REAL_COMMENTS, AT)["checks"], gh_facts.NC)
        self.assertNotEqual(gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, REAL_COMMENTS, AT)["checks"], gh_facts.NC)      # pages: 1 is a counter, no veto

    def test_checks_for_another_commit_are_not_checked(self):
        ck = copy.deepcopy(REAL_CHECKS)
        ck["detail"]["sha"] = "b" * 40
        f = gh_facts.facts_of(REAL_PRGET, ck, REAL_COMMENTS, AT)
        self.assertEqual((f["checks"], f["approvals"]["tests"]), (gh_facts.NC, gh_facts.NC))
        self.assertEqual(f["not_checked_why"]["checks"], "the checks are for another commit (payload sha %s, PR head %s)" % ("b" * 40, REAL_H))
        del ck["detail"]["sha"]
        f = gh_facts.facts_of(REAL_PRGET, ck, REAL_COMMENTS, AT)
        self.assertEqual(f["checks"], gh_facts.NC)
        self.assertEqual(f["not_checked_why"]["checks"], "the checks are for another commit (payload sha None, PR head %s)" % REAL_H)
        self.assertNotEqual(gh_facts.facts_of(REAL_PRGET, REAL_CHECKS, REAL_COMMENTS, AT)["checks"], gh_facts.NC)      # match

    def test_bare_empty_list_is_not_checked_for_comments_and_checks(self):
        empty = {"status": "done", "detail": []}
        f = gh_facts.facts_of(PR, empty, empty, AT)
        self.assertEqual((f["checks"], f["reads"]), (gh_facts.NC, gh_facts.NC))
        self.assertEqual(f["not_checked_why"]["checks"], "an empty answer with no flags is not proof of no checks")
        self.assertEqual(f["not_checked_why"]["reads"], "an empty answer with no flags is not proof of no comments")


BFR = "insyncalan/bifrost-2.0"


def _bf_checks(names):
    runs = [{"name": n, "status": "completed", "conclusion": "success", "completed_at": "2026-12-01T08:0%d:00Z" % i} for i, n in enumerate(names)]
    return {"status": "done", "detail": {"sha": H, "check_total": len(runs), "pages": 1, "complete": True, "status_total": 0, "statuses_complete": True, "check_runs": runs, "statuses": []}}


def _open_pr(**extra):
    d = copy.deepcopy(PR)
    p = d["detail"]["pr"]
    for k in ("merged", "merged_at", "merge_commit_sha", "user", "user_login", "built_by", "merged_by", "base"):
        p.pop(k, None)
    p.update(state="open", **extra)
    return d


class CheckNameTable(unittest.TestCase):
    def test_bifrost_engine_is_the_tests_run_and_scan_is_not_checked_with_the_reason(self):
        f = gh_facts.facts_of(_open_pr(), _bf_checks(["engine"]), COMMENTS, AT, repo_name=BFR)
        self.assertEqual((f["approvals"]["tests"], f["approvals"]["scan"]), ("pass", gh_facts.NC))
        self.assertEqual(f["not_checked_why"]["approvals.scan"], "no Scan check run on this commit (bifrost has only: engine)")
        self.assertEqual(f["check_source_names"], {"Bifrost CI": "engine"})
        self.assertEqual([r[0] for r in f["checks"]["runs"]], ["Bifrost CI"])
        self.assertEqual([r[0] for r in f["gh_state"]["checks"]], ["Bifrost CI"])
        g, notes = gh_state_writer.gh_state_patch({"pr": 7}, dict(f["gh_state"], repo=BFR))      # the writer takes it as Tests passed, Scan missing: recorded partially, never a scan pass
        self.assertEqual([r[0] for r in g["checks"]["runs"]], ["Tests passed"])
        self.assertTrue(any("no 'Scan' run" in n for n in notes))

    def test_bifrost_with_a_scan_run_has_no_scan_reason(self):
        f = gh_facts.facts_of(_open_pr(), _bf_checks(["engine", "Scan"]), COMMENTS, AT, repo_name=BFR)
        self.assertEqual((f["approvals"]["tests"], f["approvals"]["scan"]), ("pass", "pass"))
        self.assertNotIn("approvals.scan", f["not_checked_why"])

    def test_clark_read_does_not_map_engine(self):
        for repo in ("insyncalan/clark", None):
            f = gh_facts.facts_of(_open_pr(), _bf_checks(["engine"]), COMMENTS, AT, repo_name=repo)
            self.assertEqual((f["approvals"]["tests"], f["approvals"]["scan"]), (gh_facts.NC, gh_facts.NC))
            self.assertEqual([r[0] for r in f["checks"]["runs"]], ["engine"])
            self.assertNotIn("check_source_names", f)
            self.assertNotIn("approvals.scan", f["not_checked_why"])

    def test_unknown_names_are_ignored_and_clark_default_is_unchanged(self):
        f = gh_facts.facts_of(_open_pr(), _bf_checks(["lint", "engine"]), COMMENTS, AT, repo_name=BFR)
        self.assertEqual([r[0] for r in f["checks"]["runs"]], ["lint", "Bifrost CI"])
        self.assertEqual(f["not_checked_why"]["approvals.scan"], "no Scan check run on this commit (bifrost has only: engine, lint)")
        c = gh_facts.facts_of(PR, CHECKS, COMMENTS, AT)
        self.assertEqual((c["approvals"]["tests"], c["approvals"]["scan"]), ("pass", "pass"))

    def test_table_keys_off_the_repo_name_not_a_global(self):
        a = gh_facts.facts_of(_open_pr(), _bf_checks(["engine"]), COMMENTS, AT, repo_name=BFR)
        b = gh_facts.facts_of(_open_pr(), _bf_checks(["engine"]), COMMENTS, AT, repo_name="insyncalan/clark")
        self.assertEqual((a["approvals"]["tests"], b["approvals"]["tests"]), ("pass", gh_facts.NC))


def _bb(*lines, **kw):
    return gh_facts.facts_of(_open_pr(built_by=list(lines), **kw), CHECKS, COMMENTS, AT)


def _body(body, **kw):
    return gh_facts.facts_of(_open_pr(body_head=body, body_len=len(body), **kw), CHECKS, COMMENTS, AT)


class PrAuthor(unittest.TestCase):
    def test_user_login_is_read(self):
        # changed: the login is now pr_login, and with no Built by it is NOT pr_author
        f = gh_facts.facts_of(_open_pr(user_login="author9"), CHECKS, COMMENTS, AT)
        self.assertEqual(f["pr_login"], "author9")
        self.assertEqual(f["pr_author"], gh_facts.NC)
        self.assertIn("pr_author", f["not_checked"])

    def test_user_login_beats_the_older_user_key(self):
        # changed: neither login feeds pr_author; built_by does
        f = gh_facts.facts_of(_open_pr(user_login="author9", user={"login": "old"}, built_by=["Built by: Cap"]), CHECKS, COMMENTS, AT)
        self.assertEqual((f["pr_author"], f["pr_login"]), ("Cap", "author9"))

    def test_older_user_login_key_still_read(self):
        # changed: the older user.login is not read at all
        f = gh_facts.facts_of(_open_pr(user={"login": "old"}), CHECKS, COMMENTS, AT)
        self.assertEqual(f["pr_author"], gh_facts.NC)
        self.assertNotIn("pr_login", f)

    def test_absent_empty_or_non_string_is_not_checked_with_the_reason(self):
        # changed: the reason is the built_by one (body_len not given, head 0)
        for kw in ({}, {"user_login": ""}, {"user_login": "  "}, {"user_login": None}, {"user_login": 5}, {"user_login": {"login": "x"}}):
            f = gh_facts.facts_of(_open_pr(**kw), CHECKS, COMMENTS, AT)
            self.assertEqual(f["pr_author"], gh_facts.NC, kw)
            self.assertIn("pr_author", f["not_checked"])
            self.assertEqual(f["not_checked_why"]["pr_author"], "the PR read does not give the whole body (body_len not given, head 0): built_by is missing", kw)
            self.assertNotIn("pr_login", f, kw)

    def test_one_line_ok_with_spaces_and_no_space(self):
        for line, want in (("Built by: Cap", "Cap"), ("  Built by:   Cap  ", "Cap"), ("Built by:Cap", "Cap"), ("Built by: Cap (QA lead)", "Cap"), ("built by: cap", "cap"),
                           ("Built by: A and B", "A"), ("Built by: A AND B", "A"), ("Built by: A, B", "A"), ("Cap", "Cap")):
            f = _bb(line)
            self.assertEqual(f["pr_author"], want, line)
            self.assertNotIn("pr_author", f["not_checked"])

    def test_none_empty_list_and_two_lines_are_not_checked(self):
        f = _bb()
        self.assertEqual((f["pr_author"], f["not_checked_why"]["pr_author"]), (gh_facts.NC, "the PR body has no Built by line"))
        f = _bb("Built by: A", "Built by: B")
        self.assertEqual((f["pr_author"], f["not_checked_why"]["pr_author"]), (gh_facts.NC, "the PR body has 2 Built by lines"))
        f = _bb("Built by: A", "Built by: A", "Built by: A")
        self.assertEqual(f["not_checked_why"]["pr_author"], "the PR body has 3 Built by lines")      # equal lines still NC
        f = _bb("Built by:")
        self.assertEqual((f["pr_author"], f["not_checked_why"]["pr_author"]), (gh_facts.NC, "the PR body has a Built by line with no name"))

    def test_non_list_built_by_is_not_checked(self):
        for bad in ("Cap", None, 5, {"a": 1}, ["Cap", 5]):
            f = gh_facts.facts_of(_open_pr(built_by=bad, body_head="Built by: Z", body_len=10), CHECKS, COMMENTS, AT)
            self.assertEqual(f["pr_author"], gh_facts.NC, bad)
            self.assertEqual(f["not_checked_why"]["pr_author"], "the PR read built_by is not a list of strings", bad)

    def test_short_body_falls_back_on_body_head_matcher(self):
        self.assertEqual(_body("intro\nBuilt by: Cap (QA lead)\nend")["pr_author"], "Cap")
        self.assertEqual(_body("Built by: A and B")["pr_author"], "A")
        f = _body("nothing here")
        self.assertEqual(f["not_checked_why"]["pr_author"], "the PR body has no Built by line")
        f = _body("Built by: A\nbuilt by: A")
        self.assertEqual(f["not_checked_why"]["pr_author"], "the PR body has 2 Built by lines")

    def test_matcher_ignores_quotes_fences_and_mid_line(self):
        for body in ("> Built by: Cap", "```\nBuilt by: X\n```", "~~~\nBuilt by: X\n~~~", "see Built by: X", "- Built by: X"):
            f = _body(body)
            self.assertEqual(f["not_checked_why"]["pr_author"], "the PR body has no Built by line", body)
        f = _body("```\nBuilt by: X\n```\nBuilt by: Cap\n> Built by: Q")
        self.assertEqual(f["pr_author"], "Cap")

    def test_long_body_without_built_by_is_not_checked_with_the_reason(self):
        f = gh_facts.facts_of(_open_pr(body_head="Built by: Cap" + " " * 287, body_len=1819), CHECKS, COMMENTS, AT)
        self.assertEqual(f["pr_author"], gh_facts.NC)
        self.assertEqual(f["not_checked_why"]["pr_author"], "the PR read does not give the whole body (body_len 1819, head 300): built_by is missing")

    def test_login_never_becomes_pr_author(self):
        f = gh_facts.facts_of(_open_pr(user_login="login-z", user={"login": "login-y"}, built_by=["Built by: builder-b"]), CHECKS, COMMENTS, AT)
        self.assertEqual((f["pr_author"], f["pr_login"]), ("builder-b", "login-z"))
        self.assertNotEqual(f["pr_author"], f["pr_login"])
        f = gh_facts.facts_of(_open_pr(user_login="login-z", built_by=[]), CHECKS, COMMENTS, AT)
        self.assertEqual((f["pr_author"], f["pr_login"]), (gh_facts.NC, "login-z"))
        f = gh_facts.facts_of(_open_pr(user_login="login-z", body_head="Built by: login-z", body_len=500), CHECKS, COMMENTS, AT)
        self.assertEqual((f["pr_author"], f["pr_login"]), (gh_facts.NC, "login-z"))

    def test_pr_login_only_from_a_non_empty_string(self):
        for v in ("", "  ", None, 5, {"login": "x"}):
            self.assertNotIn("pr_login", gh_facts.facts_of(_open_pr(user_login=v), CHECKS, COMMENTS, AT), v)



class BotLoginAsBuiltBy(unittest.TestCase):
    def test_a_bot_login_written_as_the_builder_is_not_checked(self):
        for name in ("insyncalan", "dume", "InsyncAlan", "DUME", "dume (bot)"):
            a, why = gh_facts._built_by_author({"built_by": ["Built by: " + name]})
            self.assertIsNone(a, name)
            self.assertTrue(why.startswith("the Built by name is a bot login ("), (name, why))
        for name in ("dume\u200b", "\uff24\uff35\uff2d\uff25", "ins\u200byncalan", "dume\u00a0", "dume\u200b (bot)"):
            a, why = gh_facts._built_by_author({"built_by": ["Built by: " + name]})
            self.assertIsNone(a, repr(name))
            self.assertTrue(why.startswith("the Built by name is a bot login ("), (repr(name), why))
        self.assertEqual(gh_facts._built_by_author({"built_by": ["Built by: Cap"]}), ("Cap", None))
        self.assertEqual(gh_facts._built_by_author({"built_by": ["Built by: insyncalan2"]}), ("insyncalan2", None))

    def test_the_bot_list_equals_the_relay_list_of_live_gates(self):
        from bifrost import live_gates
        self.assertEqual({x.casefold() for x in gh_facts.BOT_LOGINS}, {x.casefold() for x in live_gates.RELAY_LOGINS})

    def test_gh_facts_has_no_fold_of_its_own(self):
        from bifrost import read_record
        f = getattr(gh_facts, "_fold", None)
        self.assertTrue(f is None or f is read_record.fold_text, "gh_facts must use read_record.fold_text, not a copy")
        self.assertFalse(hasattr(gh_facts, "unicodedata"))

if __name__ == "__main__":
    unittest.main()
