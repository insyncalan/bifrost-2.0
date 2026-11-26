"""reads4 (22-11, Wanda): issue.timeline, repo.get, commit.get, pr.get payload.reviews, pr.list created_at/labels, pr.list closed with 1000 rows fits the store (Part D). Fakes only.
Run: cd ~/wo && venv/bin/python -W ignore -m unittest tests/test_dume_reads4_22_11.py"""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN, CODE = Q.REPOS["plan"], Q.REPOS["code"]
NEW = ("issue.timeline", "repo.get", "commit.get")
def rq(op, payload=None, repo=PLAN, by="wanda", target=""): return Q.validate(Q.request(op, repo, target, payload if payload is not None else {}, by, "t"))
class Gh:
    def __init__(s, routes): s.routes, s.calls, s.idx, s.link = routes, [], {}, ""
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        for pre, pages in s.routes:
            if path.startswith(pre):
                i = s.idx.get(pre, 0); s.idx[pre] = i + 1; s.link = '<https://x/y?page=%d>; rel="next"' % (i + 2) if i + 1 < len(pages) else ""
                return 200, pages[min(i, len(pages) - 1)]
        return 404, None
XR = dict(event="cross-referenced", created_at="2026-11-20T10:00:00Z", actor=dict(login="u1"), source=dict(type="issue", issue=dict(number=77, state="closed", title="Fix it", pull_request=dict(merged_at="2026-11-21T00:00:00Z"), repository=dict(full_name=CODE))))
class T(unittest.TestCase):
    def test_registered_and_allow(self):
        for op in NEW:
            self.assertIn(op, Q.OPS)
            for w in Q.TEAM: self.assertTrue(Q.allowed(op, w, "/nonexistent"))
            self.assertFalse(Q.allowed(op, "stranger", "/nonexistent"))
    def test_validation(self):
        rq("issue.timeline", {}, target="5"); rq("issue.timeline", dict(n=10, max_pages=2), target="5"); rq("repo.get", {}, CODE); rq("commit.get", dict(ref="v1.3.4"), CODE); rq("pr.get", dict(reviews=True), CODE, target="3"); rq("pr.get", {}, CODE, target="3")
        for op, pl, tg in (("issue.timeline", {}, ""), ("issue.timeline", dict(x=1), "5"), ("issue.timeline", dict(n=0), "5"), ("repo.get", dict(a=1), ""), ("commit.get", {}, ""), ("commit.get", dict(ref="a..b"), ""), ("commit.get", dict(ref="x", more=1), ""), ("pr.get", dict(reviews="y"), "3"), ("pr.get", dict(foo=1), "3")):
            with self.assertRaises(Q.Invalid, msg=(op, pl)): rq(op, pl, target=tg)
    def test_timeline(self):
        lab = dict(event="labeled", created_at="2026-11-19T00:00:00Z", actor=dict(login="u"), label=dict(name="x"))
        gh = Gh([("repos/%s/issues/5/timeline" % PLAN, [[XR, lab] + [dict(event="commented", id=i, created_at="t", actor=dict(login="u")) for i in range(98)], [dict(event="closed", created_at="t", commit_id="c" * 40)]])])
        r = C.execute(rq("issue.timeline", {}, target="5"), False, gh); d = r["detail"]
        self.assertEqual((r["status"], d["count"], d["pages"], d["complete"]), ("done", 101, 2, True)); self.assertEqual(d["store"], "timeline.clark-plan.5")
        x = d["cross_references"][0]; self.assertEqual((x["source_number"], x["source_type"], x["source_state"], x["source_merged"], x["source_repo"]), (77, "pr", "closed", True, CODE))
        self.assertEqual(d["by_event"]["labeled"], 1); self.assertIn("timeline.clark-plan.5", r.get("_data", d.get("_data", {})) if "_data" in r else d["_data"])
        d2 = C.execute(rq("issue.timeline", dict(max_pages=1), target="5"), False, Gh([("repos/%s/issues/5/timeline" % PLAN, [[XR] * 100, [XR]])]))["detail"]; self.assertFalse(d2["complete"])
    def test_repo_get(self):
        d = C.execute(rq("repo.get", {}, CODE), False, Gh([("repos/%s" % CODE, [dict(name="clark", full_name=CODE, private=True, default_branch="main", archived=False, visibility="private", secret="no")])]))["detail"]
        self.assertEqual(d, dict(name="clark", full_name=CODE, private=True, default_branch="main", archived=False, visibility="private"))
    def test_commit_get(self):
        gh = Gh([("repos/%s/commits/v1.3.4" % CODE, [dict(sha="a" * 40, author=dict(login="alan"), commit=dict(author=dict(date="2026-11-20T00:00:00Z", email="e@x"), message="first line\n\nbody"), files=[1])])])
        d = C.execute(rq("commit.get", dict(ref="v1.3.4"), CODE), False, gh)["detail"]
        self.assertEqual((d["sha"], d["date"], d["author"], d["message"]), ("a" * 40, "2026-11-20T00:00:00Z", "alan", "first line")); self.assertNotIn("e@x", json.dumps(d))
    def test_commit_get_missing_fails(self):
        r = C.execute(rq("commit.get", dict(ref="nope"), CODE), False, Gh([("repos/%s/commits/other" % CODE, [{}])]))
        self.assertNotEqual(r["status"], "done")
    def test_pr_get_reviews(self):
        pr = dict(number=3, title="t", state="open", head=dict(sha="a" * 40), base=dict(ref="main"), mergeable_state="clean", created_at="c", labels=[dict(name="l")], body="b")
        rev = [dict(user=dict(login="a"), state="CHANGES_REQUESTED", submitted_at="1"), dict(user=dict(login="a"), state="APPROVED", submitted_at="2"), dict(user=dict(login="b"), state="COMMENTED", submitted_at="3")]
        d = C.execute(rq("pr.get", dict(reviews=True), CODE, target="3"), False, Gh([("repos/%s/pulls/3/reviews" % CODE, [rev]), ("repos/%s/pulls/3" % CODE, [pr])]))["detail"]["pr"]
        self.assertEqual((d["review_decision_derived"], d["reviews_latest"]["a"], d["created_at"], d["labels"], d["mergeable_state"]), ("APPROVED", "APPROVED", "c", ["l"], "clean"))
        gh = Gh([("repos/%s/pulls/3" % CODE, [pr])]); d = C.execute(rq("pr.get", {}, CODE, target="3"), False, gh)["detail"]["pr"]; self.assertNotIn("review_decision_derived", d); self.assertEqual(len(gh.calls), 1)
    def prs(self, n, big=True):
        return [dict(number=i, title="T" * 200, state="closed", draft=False, head=dict(sha="a" * 40, ref="branch-%d" % i), base=dict(ref="main"), created_at="2026-11-01T00:00:00Z", updated_at="2026-11-02T00:00:00Z", merged_at="2026-11-02T00:00:00Z", merge_commit_sha="b" * 40, html_url="https://github.com/x/y/pull/%d" % i, labels=[dict(name="l%d" % k) for k in range(3)], body="B" * (3000 if big else 5)) for i in range(n)]
    def test_pr_list_has_created_at_and_labels(self):
        d = C.execute(rq("pr.list", dict(state="closed"), CODE), False, Gh([("repos/%s/pulls?" % CODE, [self.prs(3, False)])]))["detail"]
        self.assertFalse(d["truncated_bodies"]); self.assertEqual((d["prs"][0]["created_at"], d["prs"][0]["labels"]), ("2026-11-01T00:00:00Z", ["l0", "l1", "l2"])); self.assertFalse(d["fields_trimmed"])
    def test_pr_list_1000_rows_fits_store_and_says_trimmed(self):
        pages = [self.prs(100) for _ in range(10)]
        r = C.execute(rq("pr.list", dict(state="closed", max_pages=10), CODE), False, Gh([("repos/%s/pulls?" % CODE, pages)])); d = r["detail"]
        self.assertEqual(r["status"], "done"); self.assertEqual(d["count"], 1000); self.assertTrue(d["truncated_bodies"]); self.assertTrue(d["fields_trimmed"]); self.assertIn("created_at", d["trimmed_fields_kept"])
        doc = d["_data"][d["store"]]; rows = json.loads(doc["body"]); self.assertEqual(len(rows), 1000); self.assertLessEqual(len(doc["body"]), 800000)
        for k in ("number", "title", "state", "head_ref", "merged_at", "created_at", "labels"): self.assertIn(k, rows[0])
        self.assertNotIn("body", rows[0]); self.assertTrue(doc.get("truncated"))
        self.assertTrue(d["result_rows_cut"] or len(json.dumps(d["prs"])) < 450000); self.assertLess(len(json.dumps(d["prs"])), 450000)
    def test_fit_text_still_too_big_is_fatal_not_silent(self):
        with self.assertRaises(C.Fatal): C.fit_text([dict(x="y" * 900000)], [lambda r: r])
if __name__ == "__main__": unittest.main()
