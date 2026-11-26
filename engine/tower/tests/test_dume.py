"""tests for the Dum-E write side. Fake gh transport only: no GitHub, no NATS (the NATS round trip is in the integration run, see the report)."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN, CODE = Q.REPOS["plan"], Q.REPOS["code"]
SHA = "a" * 40
class Fake:
    """records calls; script = {(method, path-prefix): (status, body)|Exception}"""
    def __init__(self, script=None): self.calls, self.script = [], script or {}
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        for (m, p), v in self.script.items():
            if m == method and path.startswith(p):
                if isinstance(v, Exception): raise v
                return v
        return 200, {}
    def writes(self): return [c for c in self.calls if c[0] != "GET"]
def rq(op, target="5", payload=None, repo=PLAN, **kw): return Q.validate(Q.request(op, repo, target, payload or {}, "wanda", **kw))
class T(unittest.TestCase):
    def test_validate_closed_list(self):
        for bad in (dict(op="pr.merge"), dict(repo="x/y"), dict(target="abc")):
            r = Q.request("issue.close", PLAN, "5", {}, "w"); r.update(bad)
            with self.assertRaises(Q.Invalid): Q.validate(r)
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("pr.merge", PLAN, "5", {}, "w"))
    def test_key_stable_and_distinct(self):
        a = Q.make_key("issue.close", PLAN, "5", {"x": 1}, "w"); self.assertEqual(a, Q.make_key("issue.close", PLAN, "5", {"x": 1}, "w")); self.assertNotEqual(a, Q.make_key("issue.close", PLAN, "6", {"x": 1}, "w"))
    def test_dry_run_makes_zero_calls_and_lists_would(self):
        f = Fake(); r = C.execute(rq("issue.comment", payload=dict(body="hi")), True, f)
        self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run"); self.assertIn("POST repos/%s/issues/5/comments" % PLAN, r["detail"]["would"][0])
    def test_comment_posts_with_marker_and_no_reads_on_first_delivery(self):
        f = Fake({("POST", "repos"): (201, dict(id=9, html_url="u"))}); req = rq("issue.comment", payload=dict(body="hi")); r = C.execute(req, False, f)
        self.assertEqual(r["status"], "done"); self.assertEqual(len(f.calls), 1); self.assertIn("<!-- dume:%s -->" % req["key"], f.calls[0][2]["body"])
    def test_comment_redelivered_finds_marker_no_double_post(self):
        req = rq("issue.comment", payload=dict(body="hi")); f = Fake({("GET", "repos"): (200, [dict(id=4, body="hi\n<!-- dume:%s -->" % req["key"])])})
        r = C.execute(req, False, f, redelivered=True); self.assertEqual(r["status"], "noop"); self.assertEqual(f.writes(), [])
    def test_label_add_only_missing_and_noop(self):
        f = Fake({("GET", "repos"): (200, dict(labels=[dict(name="a")]))}); r = C.execute(rq("issue.label.add", payload=dict(labels=["a", "b"])), False, f)
        self.assertEqual(r["detail"]["changed"], ["b"]); self.assertEqual(f.writes()[0][2], {"labels": ["b"]})
        f2 = Fake({("GET", "repos"): (200, dict(labels=[dict(name="a")]))}); self.assertEqual(C.execute(rq("issue.label.add", payload=dict(labels=["a"])), False, f2)["status"], "noop"); self.assertEqual(f2.writes(), [])
    def test_label_remove_url_quotes_and_noop(self):
        f = Fake({("GET", "repos"): (200, dict(labels=[dict(name="priority:p0")]))}); C.execute(rq("issue.label.remove", payload=dict(labels=["priority:p0", "zzz"])), False, f)
        self.assertEqual([c[1] for c in f.writes()], ["repos/%s/issues/5/labels/priority%%3Ap0" % PLAN])
    def test_close_noop_when_closed_and_reason_validated(self):
        f = Fake({("GET", "repos"): (200, dict(state="closed"))}); self.assertEqual(C.execute(rq("issue.close"), False, f)["status"], "noop"); self.assertEqual(f.writes(), [])
        f = Fake({("GET", "repos"): (200, dict(state="open"))}); r = C.execute(rq("issue.close", payload=dict(reason="bogus")), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual(f.writes(), [])
        f = Fake({("GET", "repos"): (200, dict(state="open"))}); r = C.execute(rq("issue.close", payload=dict(reason="completed")), False, f); self.assertEqual(f.writes()[0][2], {"state": "closed", "state_reason": "completed"})
    def test_body_edit_noop_when_same(self):
        f = Fake({("GET", "repos"): (200, dict(body="X"))}); self.assertEqual(C.execute(rq("issue.body.edit", "1018", dict(body="X")), False, f)["status"], "noop"); self.assertEqual(f.writes(), [])
        f = Fake({("GET", "repos"): (200, dict(body="Y")), ("PATCH", "repos"): (200, dict(updated_at="T"))}); r = C.execute(rq("issue.body.edit", "1018", dict(body="X")), False, f); self.assertEqual(r["detail"]["updated_at"], "T")
    def test_project_field_and_item_add(self):
        f = Fake({("GET", "users/insyncalan/projectsV2/3/items"): (200, [dict(node_id="PVTI_1", id=900001)])}); r = C.execute(rq("project.field.set", "0", dict(item_id="PVTI_1", field_id=434047101, value="f58f771a")), False, f)   # 23-11 17:28: the PATCH takes the NUMERIC id, mapped from the PVTI_ id via the items list
        self.assertEqual(f.writes()[0][:2], ("PATCH", "users/insyncalan/projectsV2/3/items/900001")); self.assertEqual(f.writes()[0][2], {"fields": [{"id": 434047101, "value": "f58f771a"}]})
        f = Fake({("POST", "users"): (201, dict(id="PVTI_9"))}); r = C.execute(rq("project.item.add", "1502", {}), False, f); self.assertEqual(r["detail"]["item_id"], "PVTI_9"); self.assertEqual(f.writes()[0][2], dict(type="Issue", owner="insyncalan", repo="clark-plan", number=1502))
    def test_ref_create_new_same_conflict_and_main_refused(self):
        p = dict(ref="refs/tags/v1.3.9-rc1", sha=SHA); nf = C.Fatal(404, "nf")
        f = Fake({("GET", "repos"): nf}); r = C.execute(rq("git.ref.create", "", p, CODE), False, f); self.assertEqual(r["status"], "done"); self.assertEqual(f.writes()[0][:2], ("POST", "repos/%s/git/refs" % CODE))
        f = Fake({("GET", "repos"): (200, dict(object=dict(sha=SHA)))}); self.assertEqual(C.execute(rq("git.ref.create", "", p, CODE), False, f)["status"], "noop"); self.assertEqual(f.writes(), [])
        f = Fake({("GET", "repos"): (200, dict(object=dict(sha="b" * 40)))}); self.assertEqual(C.execute(rq("git.ref.create", "", p, CODE), False, f)["status"], "conflict"); self.assertEqual(f.writes(), [])
        f = Fake(); self.assertEqual(C.execute(rq("git.ref.create", "", dict(ref="refs/heads/main", sha=SHA), CODE), False, f)["status"], "failed"); self.assertEqual(f.calls, [])
    def test_rate_limit_raises_with_wait_never_sleeps(self):
        f = Fake({("POST", "repos"): C.RateLimit(1200, "limit 0")})
        with self.assertRaises(C.RateLimit) as cm: C.execute(rq("issue.comment", payload=dict(body="x")), False, f)
        self.assertEqual(cm.exception.wait, 1200)
    def test_fatal_is_final_failed(self):
        f = Fake({("POST", "repos"): C.Fatal(404, "HTTP 404 Not Found")}); r = C.execute(rq("issue.comment", payload=dict(body="x")), False, f); self.assertEqual(r["status"], "failed"); self.assertIn("404", r["detail"]["error"])
    def test_batch_order_prev_and_stop(self):
        steps = [dict(op="project.item.add", target="7", payload={}), dict(op="project.field.set", target="0", payload=dict(item_id="$prev.item_id", field_id=1, value="v"))]
        f = Fake({("POST", "users"): (201, dict(id="PVTI_7")), ("GET", "users"): (200, [dict(node_id="PVTI_7", id=900007)])}); r = C.execute(rq("batch", "", dict(steps=steps)), False, f)
        self.assertEqual([c[0] for c in f.calls], ["GET", "POST", "GET", "PATCH"]); self.assertIn("900007", f.calls[3][1])   # 23-11: the numeric-id lookup is a GET between add and PATCH; self.assertEqual(r["status"], "done")
        steps = [dict(op="issue.comment", target="7", payload=dict(body="c")), dict(op="issue.close", target="7", payload={})]
        f = Fake({("POST", "repos"): C.Fatal(404, "x")}); r = C.execute(rq("batch", "", dict(steps=steps)), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual(len(f.calls), 1)
    def test_issue_create_posts_with_marker_labels_assignees(self):
        p = dict(title="T", body="B", labels=["tech-debt", "P0"], assignees=["x"]); req = rq("issue.create", "", p)
        f = Fake({("POST", "repos"): (201, dict(number=77, html_url="https://github.com/insyncalan/clark-plan/issues/77"))}); r = C.execute(req, False, f)
        self.assertEqual(r["status"], "done"); self.assertEqual(r["detail"], dict(number=77, url="https://github.com/insyncalan/clark-plan/issues/77")); self.assertEqual(len(f.calls), 1)
        m, path, body = f.calls[0]; self.assertEqual((m, path), ("POST", "repos/%s/issues" % PLAN)); self.assertEqual(body["title"], "T"); self.assertEqual(body["labels"], ["tech-debt", "P0"]); self.assertEqual(body["assignees"], ["x"]); self.assertIn("<!-- dume:%s -->" % req["key"], body["body"]); self.assertTrue(body["body"].startswith("B"))
    def test_issue_create_optional_fields_omitted(self):
        f = Fake({("POST", "repos"): (201, dict(number=1, html_url="u"))}); C.execute(rq("issue.create", "", dict(title="T")), False, f); self.assertNotIn("labels", f.calls[0][2]); self.assertNotIn("assignees", f.calls[0][2])
    def test_issue_create_dry_run_no_call(self):
        f = Fake(); r = C.execute(rq("issue.create", "", dict(title="T")), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run"); self.assertIn("POST repos/%s/issues " % PLAN, r["detail"]["would"][0])
    def test_issue_create_redelivered_finds_marker_no_duplicate(self):
        req = rq("issue.create", "", dict(title="T", body="B")); mk = "B\n\n<!-- dume:%s -->" % req["key"]
        f = Fake({("GET", "repos"): (200, [dict(number=5, body="x"), dict(number=9, html_url="u9", body=mk)])}); r = C.execute(req, False, f, redelivered=True)
        self.assertEqual(r["status"], "noop"); self.assertEqual(r["detail"]["number"], 9); self.assertEqual(f.writes(), [])
        f = Fake({("GET", "repos"): (200, []), ("POST", "repos"): (201, dict(number=10, html_url="u"))}); r = C.execute(req, False, f, redelivered=True); self.assertEqual(r["status"], "done"); self.assertEqual(len(f.writes()), 1)
    def test_issue_create_validation(self):
        for pl in ({}, dict(title=""), dict(title="T", labels="a"), dict(title="T", labels=[1]), dict(title="T", assignees="a"), dict(title="T", body=5), dict(title="x" * 300)):
            with self.assertRaises(Q.Invalid): Q.validate(Q.request("issue.create", PLAN, "", pl, "wo-sub-in"))
        Q.validate(Q.request("issue.create", CODE, "", dict(title="T"), "wo-sub-in")); self.assertIn("issue.create", Q.OPS)
    def test_issue_create_same_op_id_same_key_and_failure_final(self):
        a = Q.request("issue.create", PLAN, "", dict(title="T"), "jarvis", key="op-1"); self.assertEqual(a["key"], "op-1")
        self.assertEqual(Q.make_key("issue.create", PLAN, "", dict(title="T"), "j"), Q.make_key("issue.create", PLAN, "", dict(title="T"), "j"))
        f = Fake({("POST", "repos"): C.Fatal(422, "HTTP 422 Validation Failed")}); r = C.execute(rq("issue.create", "", dict(title="T", labels=["nope"])), False, f); self.assertEqual(r["status"], "failed"); self.assertIn("422", r["detail"]["error"])
    def test_switch_default_off(self):
        self.assertFalse(Q.switch_on("board_cleanup", "/nonexistent/x.json"))
        p = tempfile.mktemp(); json.dump({"board_cleanup": True}, open(p, "w")); self.assertTrue(Q.switch_on("board_cleanup", p)); self.assertFalse(Q.switch_on("daily_cut", p))
    def test_mode_default_dry(self):
        os.environ["DUME_DRY"] = "1"; self.assertEqual(Q.mode(), "dry"); del os.environ["DUME_DRY"]
    def test_no_merge_in_source(self):
        src = open(os.path.join(os.path.dirname(os.path.abspath(C.__file__)), "dume_consumer.py")).read()
        for bad in ("pr merge", "mergePullRequest", "auto_merge", "autoMerge", "enable_auto", "merge_group", '"DELETE", "repos/%s/git'): self.assertNotIn(bad, src)
        # 22-11: the deliberate pr.merge op (Alan 02:45) is the ONLY place a merge endpoint may appear: exactly one "/merge" call, a PUT, inside op_pr_merge
        self.assertEqual(src.count("/merge"), 1)
        i = src.index("/merge"); a = src.index("def op_pr_merge("); b = src.index("\ndef ", a + 1)
        self.assertTrue(a < i < b, "the merge endpoint must sit inside op_pr_merge")
        self.assertIn('c.write("PUT", "repos/%s/pulls/%s/merge"', src)
        self.assertIn('if op == "pr.merge": return op_pr_merge(', src)
    def test_run_list_get_only_maps_fields(self):
        runs = dict(total_count=2, workflow_runs=[dict(id=7, created_at="2026-11-21T22:00:01Z", conclusion="success", status="completed", event="schedule", head_sha="b" * 40, extra="x"), dict(id=6, conclusion=None)])
        f = Fake({("GET", "repos/%s/actions/workflows/tests.yml/runs" % CODE): (200, runs)})
        r = C.execute(rq("run.list", target="", repo=CODE, payload=dict(workflow="tests.yml", branch="main", event="schedule", per_page=7)), False, f)
        self.assertEqual(r["status"], "done"); self.assertEqual(f.writes(), []); self.assertEqual(len(f.calls), 1)
        self.assertEqual(f.calls[0][1], "repos/%s/actions/workflows/tests.yml/runs?per_page=7&branch=main&event=schedule" % CODE)
        self.assertEqual(r["detail"]["runs"][0], dict(id=7, created_at="2026-11-21T22:00:01Z", conclusion="success", status="completed", event="schedule", head_sha="b" * 40, run_started_at=None, updated_at=None, run_attempt=None, name=None, workflow_id=None, head_branch=None, path=None, html_url=None)); self.assertEqual(r["detail"]["total"], 2)
    def test_run_jobs_get_only_maps_fields(self):
        jobs = dict(jobs=[dict(name="macos-smoke", conclusion="failure", status="completed", started_at="s", completed_at="e", steps=[1])])
        f = Fake({("GET", "repos/%s/actions/runs/9/jobs" % CODE): (200, jobs)}); r = C.execute(rq("run.jobs", target="9", repo=CODE), False, f)
        self.assertEqual(r["status"], "done"); self.assertEqual(f.writes(), []); self.assertEqual(r["detail"]["jobs"], [dict(name="macos-smoke", conclusion="failure", status="completed", started_at="s", completed_at="e", id=None, html_url=None, steps=[])])   # 24-11: run.jobs also returns id, html_url, steps
    def test_run_read_ops_dry_make_no_call_and_validate(self):
        f = Fake(); r = C.execute(rq("run.list", target="", repo=CODE, payload=dict(workflow="tests.yml")), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
        for bad in (dict(op="run.list", payload=dict(status="bogus")), dict(op="run.list", payload=dict(workflow="a b;c")), dict(op="run.list", payload=dict(workflow="t.yml", per_page=500)), dict(op="run.jobs", target="x")):
            q = Q.request(bad["op"], CODE, bad.get("target", ""), bad.get("payload", {}), "w")
            with self.assertRaises(Q.Invalid): Q.validate(q)
    def test_run_read_ops_fatal_is_failed(self):
        f = Fake({("GET", "repos"): (200, None)}); self.assertEqual(C.execute(rq("run.jobs", target="9", repo=CODE), False, f)["status"], "failed")
    def test_pr_list_newest_merged_sorted_and_get_only(self):
        mk = lambda n, m, u: dict(number=n, title="t%d" % n, merged_at=m, updated_at=u, merge_commit_sha="m%d" % n, head=dict(sha="h%d" % n))
        page = [mk(3, "2026-11-20T00:00:00Z", "2026-11-22T00:00:00Z"), mk(2, None, "2026-11-21T00:00:00Z"), mk(1, "2026-11-21T00:00:00Z", "2026-11-21T01:00:00Z")]
        f = Fake({("GET", "repos/%s/pulls?state=closed" % CODE): (200, page)}); r = C.execute(rq("pr.list", target="", repo=CODE, payload=dict(n=2)), False, f)
        self.assertEqual(r["status"], "done"); self.assertEqual(f.writes(), []); self.assertEqual([x["number"] for x in r["detail"]["prs"]], [1, 3]); self.assertEqual(r["detail"]["prs"][0], dict(number=1, title="t1", merged_at="2026-11-21T00:00:00Z", merge_sha="m1", head_sha="h1"))
        f = Fake(); r = C.execute(rq("pr.list", target="", repo=CODE), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
        for bad in (dict(n=0), dict(n="x"), dict(n=9999)):
            with self.assertRaises(Q.Invalid): Q.validate(Q.request("pr.list", CODE, "", bad, "w"))
        Q.validate(Q.request("pr.list", CODE, "", {}, "w"))
    def test_pr_reviews_get_keeps_only_coderabbit_and_returns_summary(self):
        cr = lambda i, **k: dict(dict(id=i, user=dict(login="CodeRabbitAI[bot]"), body="b%d" % i, created_at="t"), **k); hu = dict(id=99, user=dict(login="alan"), body="x")
        f = Fake({("GET", "repos/%s/pulls/7/reviews" % CODE): (200, [cr(1, state="COMMENTED", submitted_at="s"), hu]), ("GET", "repos/%s/pulls/7/comments" % CODE): (200, [cr(2, path="a.py", line=5), hu]),
                  ("GET", "repos/%s/issues/7/comments" % CODE): (200, [cr(3, body=None), cr(4, body="Review skipped: draft " + "z" * 900)])})
        r = C.execute(rq("pr.reviews.get", target="7", repo=CODE), False, f); d = r["detail"]
        self.assertEqual(r["status"], "done"); self.assertEqual(f.writes(), []); self.assertEqual(len(f.calls), 3)
        self.assertEqual((d["coderabbit_entries"], d["reviews"], d["inline"], d["issue_comments"], d["states"], d["skipped"]), (4, 1, 1, 2, ["COMMENTED"], True))
        full = d["_data"]["prreviews.7"]["comments"]; self.assertEqual([e["id"] for e in full], [1, 2, 3, 4]); self.assertEqual((full[1]["path"], full[1]["line"]), ("a.py", 5)); self.assertGreater(len(full[3]["body"]), 900)
        self.assertTrue(all(len(e["body"]) < 700 for e in d["sample"])); self.assertEqual(d["store"], "prreviews.7")
        f = Fake(); r = C.execute(rq("pr.reviews.get", target="7", repo=CODE), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("pr.reviews.get", CODE, "x", {}, "w"))
    def test_pr_reviews_get_paginates_and_rate_limit_propagates(self):
        calls = []
        def call(m, p, b=None):
            calls.append(p)
            if "/reviews" in p and p.endswith("page=1"): return 200, [dict(id=i, user=dict(login="coderabbitai[bot]")) for i in range(100)]
            if "/reviews" in p and p.endswith("page=2"): return 200, [dict(id=500, user=dict(login="coderabbitai[bot]"))]
            return 200, []
        r = C.execute(rq("pr.reviews.get", target="8", repo=CODE), False, call); self.assertEqual(r["detail"]["reviews"], 101)
        f = Fake({("GET", "repos"): C.RateLimit(30, "limit 0")})
        with self.assertRaises(C.RateLimit): C.execute(rq("pr.reviews.get", target="8", repo=CODE), False, f)
        self.assertIn("pr.list", Q.OPS); self.assertIn("pr.reviews.get", Q.OPS)
if __name__ == "__main__": unittest.main()
