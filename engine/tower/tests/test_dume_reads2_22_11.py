"""reads2 (22-11, Wanda): run.get, run.list status/no-workflow, pr.list state form, pr.get, commit.checks, issue.comments.list (READ), issue.comment.edit (WRITE, jarvis/wanda).
Fakes only: no GitHub, no NATS. Run: cd ~/wo && venv/bin/python -W ignore tests/test_dume_reads2_22_11.py"""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN, CODE, SH = Q.REPOS["plan"], Q.REPOS["code"], Q.READ_ONLY_REPOS["shield"]
SHA = "c" * 40
def rq(op, target="", payload=None, repo=CODE, by="wanda"): return Q.validate(Q.request(op, repo, target, payload if payload is not None else {}, by, "t"))
class Gh:
    """fake gh_call: answers by path prefix from a list of (prefix, [pages]); self.link mimics gh_call.link (rel=next while pages remain)"""
    def __init__(s, routes): s.routes, s.calls, s.idx, s.link = routes, [], {}, ""
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        for pre, pages in s.routes:
            if path.startswith(pre):
                i = s.idx.get(pre, 0); s.idx[pre] = i + 1; s.link = '<https://x/y?page=%d>; rel="next"' % (i + 2) if i + 1 < len(pages) else ""
                return 200, pages[min(i, len(pages) - 1)]
        return 404, None
def pr(i, **k): return dict(dict(number=i, title="T%d" % i, body="b%d" % i, state="open", draft=False, head=dict(sha="a" * 40, ref="br%d" % i), base=dict(ref="main"), updated_at="2026-11-22T10:00:00Z", merged_at=None, merge_commit_sha=None, mergeable_state=None, html_url="u"), **k)
class T(unittest.TestCase):
    def test_ops_registered_and_allow_defaults(self):
        for op in ("run.get", "pr.get", "commit.checks", "issue.comments.list", "issue.comment.edit"): self.assertIn(op, Q.OPS)
        nofile = "/nonexistent"
        for op in ("run.get", "pr.get", "commit.checks", "issue.comments.list"):
            for w in Q.TEAM: self.assertTrue(Q.allowed(op, w, nofile), (op, w))
            self.assertFalse(Q.allowed(op, "stranger", nofile))
        self.assertTrue(Q.allowed("issue.comment.edit", "jarvis", nofile)); self.assertTrue(Q.allowed("issue.comment.edit", "wanda", nofile))
        for w in ("cap", "banner", "stark", "romanoff", "friday", "tower", "bifrost_ready"): self.assertFalse(Q.allowed("issue.comment.edit", w, nofile), w)
    def test_live_allow_file_has_the_script_requesters(self):
        for op in ("run.get", "pr.get", "commit.checks", "issue.comments.list"):
            for w in ("bifrost_ready", "bifrost_live", "done_check", "wanda"): self.assertTrue(Q.allowed(op, w), (op, w))
        self.assertFalse(Q.allowed("issue.comment.edit", "bifrost_ready"))
    def test_validation(self):
        rq("run.get", "123"); rq("pr.get", "5"); rq("commit.checks", "", dict(sha=SHA)); rq("issue.comments.list", "9", dict(since="2026-11-22T00:00:00Z", max_pages=3), PLAN); rq("issue.comment.edit", "77", dict(body="x"), PLAN, "jarvis")
        rq("run.list", "", dict(status="failure")); rq("run.list", "", {}); rq("run.list", "", dict(workflow="t.yml", status="queued", page=2)); rq("pr.list", "", dict(state="all", n=2000, max_pages=5))
        bad = [("run.get", "x", {}), ("pr.get", "", {}), ("commit.checks", "", dict(sha="abc")), ("commit.checks", "", {}), ("issue.comments.list", "x", {}), ("issue.comments.list", "1", dict(since="; rm")), ("issue.comments.list", "1", dict(max_pages=0)),
               ("issue.comment.edit", "abc", dict(body="x")), ("issue.comment.edit", "5", {}), ("issue.comment.edit", "5", dict(body="  ")), ("issue.comment.edit", "5", dict(body="x", extra=1)), ("issue.comment.edit", "5", dict(body="x" * 70000)),
               ("run.list", "", dict(status="bogus")), ("run.list", "", dict(page=0)), ("pr.list", "", dict(state="merged")), ("pr.list", "", dict(state="open", n=5001)), ("pr.list", "", dict(n=501)), ("pr.list", "", dict(state="open", max_pages=51))]
        for op, tg, pl in bad:
            with self.assertRaises(Q.Invalid, msg=(op, pl)): rq(op, tg, pl, CODE, "wanda")
    def test_edit_refused_for_leads(self):
        for w in ("cap", "stark", "romanoff"):
            with self.assertRaises(Q.Invalid): rq("issue.comment.edit", "5", dict(body="x"), PLAN, w)
    def test_shield_read_only(self):
        for op, tg, pl in (("pr.get", "5", {}), ("run.get", "5", {}), ("commit.checks", "", dict(sha=SHA))): rq(op, tg, pl, SH)
        with self.assertRaises(Q.Invalid): rq("issue.comment.edit", "5", dict(body="x"), SH, "jarvis")
        with self.assertRaises(Q.Invalid): rq("issue.comments.list", "5", {}, SH)
    def test_run_get(self):
        x = dict(id=9, name="tests", status="completed", conclusion="failure", event="push", head_sha=SHA, head_branch="main", workflow_id=3, run_attempt=2, created_at="c", updated_at="u", run_started_at="s", path=".github/workflows/t.yml", html_url="h", junk=1)
        gh = Gh([("repos/%s/actions/runs/9" % CODE, [x])]); r = C.execute(rq("run.get", "9"), False, gh)
        self.assertEqual(r["status"], "done"); self.assertEqual(r["detail"]["run"]["conclusion"], "failure"); self.assertNotIn("junk", r["detail"]["run"]); self.assertEqual(gh.calls, [("GET", "repos/%s/actions/runs/9" % CODE, None)])
        gh = Gh([]); r = C.execute(rq("run.get", "10"), False, gh); self.assertEqual(r["status"], "failed")
    def test_run_list_status_and_no_workflow(self):
        d = dict(total_count=1, workflow_runs=[dict(id=1, status="in_progress", name="n")])
        gh = Gh([("repos/%s/actions/runs?" % CODE, [d])]); r = C.execute(rq("run.list", "", dict(status="in_progress", per_page=5, branch="main")), False, gh)
        self.assertEqual(gh.calls[0][1], "repos/%s/actions/runs?per_page=5&branch=main&status=in_progress" % CODE); self.assertEqual(r["detail"]["runs"][0]["status"], "in_progress"); self.assertIsNone(r["detail"]["workflow"])
        gh = Gh([("repos/%s/actions/workflows/t.yml/runs?" % CODE, [d])]); C.execute(rq("run.list", "", dict(workflow="t.yml", status="failure", page=2)), False, gh)
        self.assertEqual(gh.calls[0][1], "repos/%s/actions/workflows/t.yml/runs?per_page=10&status=failure&page=2" % CODE)
    def test_pr_list_old_form_unchanged(self):
        gh = Gh([("repos/%s/pulls?state=closed" % CODE, [[dict(pr(1), merged_at="2026-11-22T09:00:00Z", merge_commit_sha="m")]])]); r = C.execute(rq("pr.list", "", dict(n=5)), False, gh)
        self.assertEqual(r["detail"]["prs"][0]["merge_sha"], "m"); self.assertIn("head_sha", r["detail"]["prs"][0])
    def test_pr_list_state_pages_and_store(self):
        p1 = [pr(i) for i in range(1, 101)]; p2 = [pr(101, merged_at="m", merge_commit_sha="z" * 40, state="closed")]
        gh = Gh([("repos/%s/pulls?state=all" % CODE, [p1, p2])]); r = C.execute(rq("pr.list", "", dict(state="all")), False, gh); d = r["detail"]
        self.assertEqual((r["status"], d["count"], d["pages"], d["complete"]), ("done", 101, 2, True)); self.assertEqual(len(gh.calls), 2)
        self.assertEqual(gh.calls[1][1], "repos/%s/pulls?state=all&sort=updated&direction=desc&per_page=100&page=2" % CODE)
        row = d["prs"][-1]; self.assertEqual((row["merged_at"], row["merge_commit_sha"], row["base_ref"], row["head_sha"]), ("m", "z" * 40, "main", "a" * 40)); self.assertNotIn("body", row); self.assertEqual(row["body_len"], 4)
        doc = r["detail"]["_data"]["prs.clark.all"]; full = json.loads(doc["body"]); self.assertEqual(full[0]["body"], "b1"); self.assertEqual(full[0]["number"], 1)
        for k in ("number", "title", "body", "head_sha", "mergeable_state", "updated_at", "merged_at", "merge_commit_sha", "base_ref"): self.assertIn(k, full[0])
    def test_pr_list_state_max_pages_and_limit(self):
        full = [pr(i) for i in range(100)]
        gh = Gh([("repos/%s/pulls?state=open" % CODE, [full, full, full])]); d = C.execute(rq("pr.list", "", dict(state="open", max_pages=2)), False, gh)["detail"]
        self.assertEqual((d["count"], d["pages"], d["complete"]), (200, 2, False))
        gh = Gh([("repos/%s/pulls?state=open" % CODE, [full, full])]); d = C.execute(rq("pr.list", "", dict(state="open", n=30)), False, gh)["detail"]
        self.assertEqual((d["count"], d["pages"]), (30, 1)); self.assertEqual(len(gh.calls), 1)
    def test_no_link_header_full_page_fails(self):
        page = [pr(i) for i in range(100)]
        def g(method, path, body=None): return 200, page   # no .link attribute at all
        r = C.execute(rq("pr.list", "", dict(state="open")), False, g)
        self.assertEqual(r["status"], "failed"); self.assertIn("Link", r["detail"]["error"])
    def test_pr_get(self):
        x = pr(5, mergeable=True, mergeable_state="clean", merged=False, body="hello " * 100)
        gh = Gh([("repos/%s/pulls/5" % CODE, [x])]); r = C.execute(rq("pr.get", "5"), False, gh); d = r["detail"]
        self.assertEqual((d["pr"]["mergeable_state"], d["pr"]["head_sha"], d["pr"]["base_ref"], d["pr"]["merged"]), ("clean", "a" * 40, "main", False)); self.assertEqual(len(d["pr"]["body_head"]), 300); self.assertEqual(d["pr"]["body_len"], 600)
        self.assertEqual(d["_data"]["pr.clark.5"]["body"], "hello " * 100)
        r = C.execute(rq("pr.get", "6"), False, Gh([])); self.assertEqual(r["status"], "failed")
    def test_commit_checks(self):
        cr1 = dict(total_count=101, check_runs=[dict(name="n%d" % i, status="completed", conclusion="success", app=dict(slug="github-actions")) for i in range(100)]); cr2 = dict(total_count=101, check_runs=[dict(name="x", status="completed", conclusion="failure")])
        gh = Gh([("repos/%s/commits/%s/check-runs" % (CODE, SHA), [cr1, cr2]), ("repos/%s/commits/%s/status" % (CODE, SHA), [dict(state="pending", total_count=1, statuses=[dict(context="ci", state="pending")])])])
        r = C.execute(rq("commit.checks", "", dict(sha=SHA)), False, gh); d = r["detail"]
        self.assertEqual((d["check_total"], len(d["check_runs"]), d["pages"], d["complete"], d["combined_state"]), (101, 101, 2, True, "pending")); self.assertEqual(d["by_result"], dict(success=100, failure=1)); self.assertTrue(d["all_completed"]); self.assertEqual(d["statuses"][0]["context"], "ci")
        self.assertTrue(all(m == "GET" for m, _, _ in gh.calls))
    def test_comments_list(self):
        mk = lambda i: dict(id=i, user=dict(login="u"), body="t%d" % i * 200, created_at="c", updated_at="u", html_url="h")
        gh = Gh([("repos/%s/issues/9/comments" % PLAN, [[mk(i) for i in range(100)], [mk(100)]])]); r = C.execute(rq("issue.comments.list", "9", dict(since="2026-11-01T00:00:00Z"), PLAN), False, gh); d = r["detail"]
        self.assertEqual((d["count"], d["pages"], d["complete"], d["store"]), (101, 2, True, "comments.clark-plan.9")); self.assertEqual(d["ids"][-1], 100); self.assertTrue(gh.calls[0][1].startswith("repos/%s/issues/9/comments?since=2026-11-01T00:00:00Z&per_page=100&page=1" % PLAN))
        self.assertEqual(len(d["_data"]["comments.clark-plan.9"]["comments"]), 101); self.assertIn("truncated", d["last"][-1]["body"])
    def test_comment_edit_write_and_noop_and_dry(self):
        cur = dict(id=77, body="old text", html_url="h"); out = dict(id=77, body="new", html_url="h2")
        class W(Gh):
            def __call__(s, method, path, body=None):
                if method == "PATCH": s.calls.append((method, path, body)); return 200, out
                return Gh.__call__(s, method, path, body)
        gh = W([("repos/%s/issues/comments/77" % PLAN, [cur])]); r = C.execute(rq("issue.comment.edit", "77", dict(body="new"), PLAN, "jarvis"), False, gh); d = r["detail"]
        self.assertEqual(r["status"], "done"); self.assertEqual(gh.calls[-1], ("PATCH", "repos/%s/issues/comments/77" % PLAN, {"body": "new"})); self.assertEqual(d["previous_len"], 8); self.assertEqual(d["_data"]["commentprev.clark-plan.77"]["body"], "old text")
        gh = W([("repos/%s/issues/comments/77" % PLAN, [cur])]); r = C.execute(rq("issue.comment.edit", "77", dict(body="old text"), PLAN, "wanda"), False, gh); self.assertEqual(r["status"], "noop"); self.assertFalse([c for c in gh.calls if c[0] == "PATCH"])
        gh = W([]); r = C.execute(rq("issue.comment.edit", "78", dict(body="n"), PLAN, "wanda"), False, gh); self.assertEqual(r["status"], "failed"); self.assertFalse([c for c in gh.calls if c[0] == "PATCH"])
        gh = W([]); r = C.execute(rq("issue.comment.edit", "77", dict(body="n"), PLAN, "wanda"), True, gh); self.assertEqual(r["status"], "dry_run"); self.assertEqual(gh.calls, [])
    def test_no_ledger_step_for_new_ops(self):
        for op, tg, pl, repo in (("issue.comment.edit", "77", dict(body="x"), PLAN), ("issue.comments.list", "9", {}, PLAN), ("pr.get", "5", {}, PLAN), ("commit.checks", "", dict(sha=SHA), PLAN)):
            self.assertIsNone(C.ledger_row(rq(op, tg, pl, repo, "wanda")), op)
    def test_dry_reads_make_no_call(self):
        for op, tg, pl in (("run.get", "9", {}), ("pr.get", "5", {}), ("commit.checks", "", dict(sha=SHA)), ("issue.comments.list", "9", {}), ("pr.list", "", dict(state="open")), ("run.list", "", {})):
            gh = Gh([]); r = C.execute(rq(op, tg, pl), True, gh); self.assertEqual((r["status"], gh.calls), ("dry_run", []), op)
if __name__ == "__main__": unittest.main()
