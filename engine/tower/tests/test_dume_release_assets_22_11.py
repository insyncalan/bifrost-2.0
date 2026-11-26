"""D7c (22-11, Wanda): Dum-E READ op release.assets (releases with body and asset metadata, no bytes) for check_release_assets. Fakes only: no GitHub, no NATS.
Run: cd ~/wo && venv/bin/python -W ignore -m unittest tests/test_dume_release_assets_22_11.py"""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
def rq(op, payload=None, repo=CODE, by="wanda", target=""): return Q.validate(Q.request(op, repo, target, payload if payload is not None else {}, by, "t"))
class Gh:
    def __init__(s, pages): s.pages, s.calls, s.link = pages, [], ""
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body)); i = int(path.split("&page=")[1].split("&")[0]) - 1
        s.link = '<https://x/y?page=%d>; rel="next"' % (i + 2) if i + 1 < len(s.pages) else ""
        return 200, s.pages[i]
def rel(i, assets=None): return dict(tag_name="v1.2.%d" % i, name="Clark %d" % i, body="sha " + "a" * 64, draft=False, prerelease=False, published_at="2026-11-20T10:00:00Z", created_at="x", secret="no",
                                     assets=assets if assets is not None else [dict(id=100 + i, name="clark-1.2.%d-mac.zip" % i, size=5, state="uploaded", digest="sha256:" + "a" * 64, created_at="2026-11-20T09:00:00Z", uploader=dict(login="x"))])
class T(unittest.TestCase):
    def test_registered_allowed_validated(self):
        self.assertIn("release.assets", Q.OPS)
        for w in Q.TEAM: self.assertTrue(Q.allowed("release.assets", w, "/nonexistent"))
        self.assertFalse(Q.allowed("release.assets", "stranger", "/nonexistent"))
        rq("release.assets", {}); rq("release.assets", dict(n=5, max_pages=2))
        for pl in (dict(x=1), dict(n=0), dict(max_pages=99)):
            with self.assertRaises(Q.Invalid): rq("release.assets", pl)
    def test_rows_assets_no_bytes_two_pages(self):
        gh = Gh([[rel(i) for i in range(100)], [rel(100, assets=[])]])
        r = C.execute(rq("release.assets"), False, gh); d = r["detail"]
        self.assertEqual((r["status"], d["count"], d["pages"], d["complete"], d["store"]), ("done", 101, 2, True, "releaseassets.clark"))
        self.assertTrue(all(c[0] == "GET" and "/releases?" in c[1] for c in gh.calls))
        doc = json.loads(d["_data"]["releaseassets.clark"]["body"]) if isinstance(d["_data"]["releaseassets.clark"], dict) and "body" in d["_data"]["releaseassets.clark"] else None
        self.assertEqual(doc[0]["assets"][0], dict(id=100, name="clark-1.2.0-mac.zip", size=5, state="uploaded", digest="sha256:" + "a" * 64, created_at="2026-11-20T09:00:00Z"))
        self.assertNotIn("secret", doc[0]); self.assertEqual(doc[100]["assets"], []); self.assertIn("a" * 64, doc[0]["body"])
    def test_limit_marks_incomplete(self):
        d = C.execute(rq("release.assets", dict(max_pages=1)), False, Gh([[rel(i) for i in range(100)], [rel(100)]]))["detail"]
        self.assertFalse(d["complete"])
if __name__ == "__main__": unittest.main()
