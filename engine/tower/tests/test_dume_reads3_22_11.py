"""reads3 (22-11, Wanda): issue.list, release.list, commit.list, pr.search (READ ops for the Mac callers). Fakes only: no GitHub, no NATS.
Run: cd ~/wo && venv/bin/python -W ignore tests/test_dume_reads3_22_11.py"""
import json, os, sys, unittest, urllib.parse
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN, CODE, SH = Q.REPOS["plan"], Q.REPOS["code"], Q.READ_ONLY_REPOS["shield"]
NEW = ("issue.list", "release.list", "commit.list", "pr.search")
def rq(op, payload=None, repo=PLAN, by="wanda"): return Q.validate(Q.request(op, repo, "", payload if payload is not None else {}, by, "t"))
class Gh:
    """fake gh_call: routes = [(path prefix, [pages])]; self.link mimics gh_call.link (rel=next while pages remain)"""
    def __init__(s, routes): s.routes, s.calls, s.idx, s.link = routes, [], {}, ""
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        for pre, pages in s.routes:
            if path.startswith(pre):
                i = s.idx.get(pre, 0); s.idx[pre] = i + 1; s.link = '<https://x/y?page=%d>; rel="next"' % (i + 2) if i + 1 < len(pages) else ""
                return 200, pages[min(i, len(pages) - 1)]
        return 404, None
def iss(i, upd="2026-11-22T10:00:%02dZ", labels=("a",), **k): return dict(dict(number=i, title="T%d" % i, state="open", labels=[dict(name=l) for l in labels], updated_at=upd % (i % 60), assignees=[dict(login="u%d" % i)]), **k)
class T(unittest.TestCase):
    def test_registered_allow_defaults_and_live_file(self):
        for op in NEW:
            self.assertIn(op, Q.OPS)
            for w in Q.TEAM: self.assertTrue(Q.allowed(op, w, "/nonexistent"), (op, w))
            self.assertFalse(Q.allowed(op, "stranger", "/nonexistent")); self.assertFalse(Q.allowed(op, "control_centre_refresh", "/nonexistent"))
            for w in ("control_centre_refresh", "backlog_refresh", "refresh_dash106", "unbuilt_rows", "wanda", "bifrost_ready", "jarvis"): self.assertTrue(Q.allowed(op, w), (op, w))   # live state/dume-allow.json
            self.assertFalse(Q.allowed(op, "stranger"))
    def test_validation_good(self):
        rq("issue.list"); rq("issue.list", dict(labels=["a", "b"], labels_match="any", state="all", n=50, max_pages=3)); rq("release.list", dict(n=5, max_pages=2)); rq("release.list")
        rq("commit.list", dict(ref="main", since="2026-11-01T00:00:00Z", until="2026-11-22T00:00:00Z", path="system/prototype/app.css", n=10)); rq("commit.list")
        rq("pr.search", dict(query="row 1262", state="closed", merged=True, n=20, max_pages=3), CODE); rq("pr.search", dict(query="x", merged=False), CODE)
    def test_validation_bad(self):
        bad = [("issue.list", dict(state="merged")), ("issue.list", dict(labels="a")), ("issue.list", dict(labels=[])), ("issue.list", dict(labels=["a,b"])), ("issue.list", dict(labels=["a", "a"])), ("issue.list", dict(labels_match="any")), ("issue.list", dict(labels=["a"], labels_match="some")),
               ("issue.list", dict(n=0)), ("issue.list", dict(n=5001)), ("issue.list", dict(n=True)), ("issue.list", dict(max_pages=51)), ("issue.list", dict(extra=1)),
               ("release.list", dict(n=0)), ("release.list", dict(max_pages=0)), ("release.list", dict(state="open")),
               ("commit.list", dict(ref="a..b")), ("commit.list", dict(ref="; rm")), ("commit.list", dict(since="yesterday")), ("commit.list", dict(until="; x")), ("commit.list", dict(path="../etc")), ("commit.list", dict(path="")), ("commit.list", dict(sha="x")),
               ("pr.search", {}), ("pr.search", dict(query="")), ("pr.search", dict(query="  ")), ("pr.search", dict(query="x\\ny".replace("\\n", "\n"))), ("pr.search", dict(query="x" * 201)), ("pr.search", dict(query="x repo:other/y")), ("pr.search", dict(query="is:issue x")),
               ("pr.search", dict(query="x", state="merged")), ("pr.search", dict(query="x", merged="yes")), ("pr.search", dict(query="x", max_pages=11)), ("pr.search", dict(query="x", n=1001))]
        for op, pl in bad:
            with self.assertRaises(Q.Invalid, msg=(op, pl)): rq(op, pl, CODE)
    def test_not_for_strangers_and_shield_refused(self):
        for op in NEW:
            with self.assertRaises(Q.Invalid): rq(op, dict(query="x") if op == "pr.search" else {}, CODE, "stranger")
            with self.assertRaises(Q.Invalid): rq(op, dict(query="x") if op == "pr.search" else {}, SH)
    def test_issue_list_pages_skips_prs_and_store(self):
        p1 = [iss(i) for i in range(1, 100)] + [iss(100, pull_request=dict(url="u"))]; p2 = [iss(101, labels=("a", "b")), iss(102, pull_request=dict(url="u"))]
        gh = Gh([("repos/%s/issues?" % PLAN, [p1, p2])]); r = C.execute(rq("issue.list", dict(labels=["a", "b"])), False, gh); d = r["detail"]
        self.assertEqual((r["status"], d["count"], d["pages"], d["complete"], d["skipped_pull_requests"]), ("done", 100, 2, True, 2)); self.assertEqual(len(gh.calls), 2)
        self.assertEqual(gh.calls[0][1], "repos/%s/issues?state=open&sort=updated&direction=desc&labels=a,b&per_page=100&page=1" % PLAN); self.assertTrue(gh.calls[1][1].endswith("page=2")); self.assertTrue(all(m == "GET" for m, _, _ in gh.calls))
        row = [x for x in d["issues"] if x["number"] == 101][0]; self.assertEqual((row["labels"], row["assignees"], row["state"]), (["a", "b"], ["u101"], "open")); self.assertNotIn(100, [x["number"] for x in d["issues"]])
        for k in ("number", "title", "state", "labels", "updated_at", "assignees"): self.assertIn(k, row)
        self.assertTrue(d["store"].startswith("issues.clark-plan.")); doc = d["_data"][d["store"]]; self.assertEqual(len(json.loads(doc["body"])), 100)
    def test_issue_list_any_merges_and_dedups(self):
        gh = Gh([("repos/%s/issues?state=closed&sort=updated&direction=desc&labels=a&" % PLAN, [[iss(1), iss(2)]]), ("repos/%s/issues?state=closed&sort=updated&direction=desc&labels=b&" % PLAN, [[iss(2), iss(3, upd="2026-11-23T00:00:%02dZ")]])])
        d = C.execute(rq("issue.list", dict(labels=["a", "b"], labels_match="any", state="closed")), False, gh)["detail"]
        self.assertEqual([x["number"] for x in d["issues"]], [3, 2, 1]); self.assertEqual((d["count"], d["pages"], d["labels_match"]), (3, 2, "any"))
        d = C.execute(rq("issue.list", dict(labels=["a", "b"], labels_match="any", n=2, state="closed")), False, Gh([("repos/%s/issues?" % PLAN, [[iss(1), iss(2), iss(3)]])]))["detail"]; self.assertEqual((d["count"], d["complete"]), (2, False))
    def test_issue_list_max_pages_and_no_labels(self):
        full = [iss(i) for i in range(100)]; gh = Gh([("repos/%s/issues?" % PLAN, [full, full, full])]); d = C.execute(rq("issue.list", dict(max_pages=2, state="all")), False, gh)["detail"]
        self.assertEqual((d["pages"], d["complete"]), (2, False)); self.assertNotIn("labels=", gh.calls[0][1]); self.assertIn("state=all", gh.calls[0][1])
    def test_release_list(self):
        mk = lambda i: dict(tag_name="v1.%d" % i, name="R%d" % i, draft=False, prerelease=i % 2 == 0, published_at="2026-11-%02dT00:00:00Z" % (i % 28 + 1), target_commitish="main", html_url="h", body="long", junk=1)
        gh = Gh([("repos/%s/releases?" % CODE, [[mk(i) for i in range(100)], [mk(100)]])]); r = C.execute(rq("release.list", {}, CODE), False, gh); d = r["detail"]
        self.assertEqual((d["count"], d["pages"], d["complete"], d["store"]), (101, 2, True, "releases.clark")); x = d["releases"][0]
        for k in ("tag_name", "name", "draft", "prerelease", "published_at", "target_commitish"): self.assertIn(k, x)
        self.assertNotIn("junk", x); self.assertEqual(len(json.loads(d["_data"]["releases.clark"]["body"])), 101)
        d = C.execute(rq("release.list", dict(n=10), CODE), False, Gh([("repos/%s/releases?" % CODE, [[mk(i) for i in range(100)], [mk(100)]])]))["detail"]; self.assertEqual((d["count"], d["pages"]), (10, 1))
    def test_commit_list_no_emails(self):
        mk = lambda i: dict(sha="%040x" % i, commit=dict(author=dict(name="N", email="secret@x.y", date="2026-11-22T0%d:00:00Z" % (i % 10)), message="first line %d\n\nbody secret@x.y" % i), author=dict(login="alan%d" % i) if i else None)
        gh = Gh([("repos/%s/commits?" % CODE, [[mk(i) for i in range(100)], [mk(100)]])]); r = C.execute(rq("commit.list", dict(ref="main", since="2026-11-01T00:00:00Z", until="2026-11-23T00:00:00Z", path="a b/c.css"), CODE), False, gh); d = r["detail"]
        self.assertEqual(gh.calls[0][1], "repos/%s/commits?sha=main&since=2026-11-01T00%%3A00%%3A00Z&until=2026-11-23T00%%3A00%%3A00Z&path=a%%20b%%2Fc.css&per_page=100&page=1" % CODE)
        self.assertEqual((d["count"], d["pages"], d["complete"]), (101, 2, True)); x = d["commits"][1]; self.assertEqual((x["author"], x["message"], x["date"]), ("alan1", "first line 1", "2026-11-22T01:00:00Z")); self.assertIsNone(d["commits"][0]["author"])
        self.assertNotIn("@", json.dumps(d)); self.assertNotIn("email", json.dumps(d)); self.assertTrue(d["store"].startswith("commits.clark."))
        gh = Gh([("repos/%s/commits?per_page" % CODE, [[mk(1)]])]); C.execute(rq("commit.list", {}, CODE), False, gh); self.assertEqual(gh.calls[0][1], "repos/%s/commits?per_page=100&page=1" % CODE)
    def test_pr_search(self):
        mk = lambda i: dict(number=i, title="T%d" % i, state="closed", draft=False, updated_at="u", body="b%d" % i, html_url="h", pull_request=dict(merged_at="m%d" % i))
        gh = Gh([("search/issues?", [dict(total_count=101, items=[mk(i) for i in range(100)]), dict(total_count=101, items=[mk(100)])])])
        r = C.execute(rq("pr.search", dict(query="row 1262 & co", state="closed", merged=True), CODE), False, gh); d = r["detail"]
        q = urllib.parse.parse_qs(urllib.parse.urlparse(gh.calls[0][1]).query)["q"][0]; self.assertEqual(q, "row 1262 & co repo:%s is:pr in:title,body is:closed is:merged" % CODE)
        self.assertEqual((r["status"], d["count"], d["total_count"], d["pages"], d["complete"]), ("done", 101, 101, 2, True)); x = d["prs"][3]
        for k in ("number", "title", "state", "head_sha", "base_ref", "mergeable_state", "updated_at", "merged_at", "merge_commit_sha", "body_len"): self.assertIn(k, x)
        self.assertEqual((x["merged_at"], x["body_len"]), ("m3", 2)); self.assertNotIn("body", x); self.assertEqual(json.loads(d["_data"][d["store"]]["body"])[0]["body"], "b0"); self.assertTrue(d["store"].startswith("prsearch.clark."))
        gh = Gh([("search/issues?", [dict(total_count=5, items=[mk(1)])])]); C.execute(rq("pr.search", dict(query="x", merged=False), CODE), False, gh)
        self.assertTrue(urllib.parse.parse_qs(urllib.parse.urlparse(gh.calls[0][1]).query)["q"][0].endswith("is:unmerged")); self.assertTrue(all(m == "GET" for m, _, _ in gh.calls))
        d = C.execute(rq("pr.search", dict(query="x"), CODE), False, Gh([("search/issues?", [dict(total_count=5000, items=[mk(1)])])]))["detail"]; self.assertFalse(d["complete"])
    def test_no_link_header_full_page_fails(self):
        for op, pl, rows in (("issue.list", {}, [iss(i) for i in range(100)]), ("release.list", {}, [dict(tag_name="v")] * 100), ("commit.list", {}, [dict(sha="a" * 40, commit={})] * 100)):
            def g(method, path, body=None, rows=rows): return 200, rows   # no .link attribute at all
            r = C.execute(rq(op, pl, CODE), False, g); self.assertEqual(r["status"], "failed", op); self.assertIn("Link", r["detail"]["error"])
        def g2(method, path, body=None): return 200, dict(total_count=100, items=[dict(number=i, pull_request={}) for i in range(100)])
        r = C.execute(rq("pr.search", dict(query="x"), CODE), False, g2); self.assertEqual(r["status"], "failed"); self.assertIn("Link", r["detail"]["error"])
    def test_not_found_page_fails(self):
        for op, pl in (("issue.list", {}), ("release.list", {}), ("commit.list", {}), ("pr.search", dict(query="x"))):
            r = C.execute(rq(op, pl, CODE), False, Gh([])); self.assertEqual(r["status"], "failed", op)
    def test_no_ledger_step_and_dry_makes_no_call(self):
        for op in NEW:
            pl = dict(query="x") if op == "pr.search" else {}; self.assertIsNone(C.ledger_row(rq(op, pl, PLAN)), op)
            gh = Gh([]); r = C.execute(rq(op, pl, CODE), True, gh); self.assertEqual((r["status"], gh.calls), ("dry_run", []), op)
        gh = Gh([]); self.assertEqual(C.execute(rq("issue.list", dict(labels=["a", "b"], labels_match="any"), CODE), True, gh)["status"], "dry_run"); self.assertEqual(gh.calls, [])
if __name__ == "__main__": unittest.main()
