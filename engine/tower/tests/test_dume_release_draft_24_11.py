"""24-11 (Wanda): Dum-E WRITE ops release.create_draft and release.asset_upload. DRAFT only, publish NOT covered. Fakes only: no GitHub, no NATS.
Run: cd ~/wo && venv/bin/python -W ignore -m unittest tests/test_dume_release_draft_24_11.py"""
import hashlib, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
def rq(op, payload, by="wanda"): return Q.validate(Q.request(op, CODE, "", payload, by, "t"))
class Gh:
    def __init__(s, tag=True, releases=None, rel=None): s.calls, s.tag, s.releases, s.rel = [], tag, releases or [], rel
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body)); C.gh_call.link = ""
        if "/git/ref/tags/" in path:
            if not s.tag: raise C.Fatal(404, "HTTP 404 Not Found")
            return 200, dict(ref="refs/tags/" + path.split("/tags/")[1])
        if method == "GET" and "/releases?" in path: return 200, s.releases
        if method == "GET" and "/releases/" in path: return 200, s.rel
        if method == "POST" and path.endswith("/releases"): return 201, dict(id=77, draft=body["draft"], prerelease=body["prerelease"], html_url="u")
        raise AssertionError("unexpected call %s %s" % (method, path))
class T(unittest.TestCase):
    def setUp(s):
        s.d = tempfile.mkdtemp(); s.notes = s.d + "/n.md"; open(s.notes, "w").write("notes"); s.f = s.d + "/a.zip"; open(s.f, "wb").write(b"zipbytes"); s.sha = hashlib.sha256(b"zipbytes").hexdigest()
        s.oU, s.oD = C.UPLOAD, C.DOWNLOAD
    def tearDown(s): C.UPLOAD, C.DOWNLOAD = s.oU, s.oD
    def cd(s, **k): return dict(dict(tag="v1.3.9", title="Clark 1.3.9", notes_file=s.notes), **k)
    def test_registered_allow_and_publish_not_covered(s):
        for op in ("release.create_draft", "release.asset_upload"):
            s.assertIn(op, Q.OPS); s.assertTrue(Q.allowed(op, "jarvis", "/nonexistent")); s.assertTrue(Q.allowed(op, "wanda", "/nonexistent")); s.assertFalse(Q.allowed(op, "cap", "/nonexistent"))
        s.assertEqual([o for o in Q.OPS if "publish" in o], ["release.publish"])   # 27-11: the one publish op (an existing draft to a full release), ordered by the build lead; its own tests: test_dume_publish_artifact_27_11.py
    def test_validation_refuses_publish_switches_and_junk(s):
        rq("release.create_draft", s.cd()); rq("release.create_draft", s.cd(prerelease=False))
        for pl in (s.cd(draft=False), s.cd(published=True), s.cd(target_commitish="main"), s.cd(tag="../x"), s.cd(tag=""), s.cd(notes_file="rel/n.md"), s.cd(notes_file="/a/../b"), s.cd(prerelease="no"), s.cd(title="")):
            with s.assertRaises(Q.Invalid): rq("release.create_draft", pl)
        rq("release.asset_upload", dict(release_id=5, file=s.f)); rq("release.asset_upload", dict(release_id=5, file=s.f, name="a.zip"))
        for pl in (dict(release_id="5", file=s.f), dict(release_id=0, file=s.f), dict(release_id=5, file="a.zip"), dict(release_id=5, file=s.f, name="a/b"), dict(release_id=5, file=s.f, draft=False)):
            with s.assertRaises(Q.Invalid): rq("release.asset_upload", pl)
        with s.assertRaises(Q.Invalid): rq("release.create_draft", s.cd(), by="cap")
        with s.assertRaises(Q.Invalid): Q.validate(Q.request("batch", CODE, "", dict(steps=[dict(op="release.create_draft", payload=s.cd())]), "wanda", "t"))
    def test_create_draft_always_draft_no_target(s):
        gh = Gh(); r = C.execute(rq("release.create_draft", s.cd()), False, gh)
        s.assertEqual(r["status"], "done"); s.assertEqual((r["detail"]["release_id"], r["detail"]["draft"]), (77, True))
        post = [c for c in gh.calls if c[0] == "POST"]; s.assertEqual(len(post), 1); s.assertIs(post[0][2]["draft"], True); s.assertNotIn("target_commitish", post[0][2]); s.assertEqual(post[0][2]["body"], "notes"); s.assertEqual(post[0][2]["tag_name"], "v1.3.9")
        s.assertFalse([c for c in gh.calls if "/git/refs" in c[1] and c[0] != "GET"])
    def test_create_draft_missing_tag_refused_no_write(s):
        gh = Gh(tag=False); r = C.execute(rq("release.create_draft", s.cd()), False, gh)
        s.assertEqual(r["status"], "failed"); s.assertIn("does not exist", r["detail"]["error"]); s.assertFalse([c for c in gh.calls if c[0] != "GET"])
    def test_create_draft_existing_is_noop(s):
        gh = Gh(releases=[dict(id=9, tag_name="v1.3.9", draft=True, html_url="u")]); r = C.execute(rq("release.create_draft", s.cd()), False, gh)
        s.assertEqual((r["status"], r["detail"]["release_id"]), ("noop", 9)); s.assertFalse([c for c in gh.calls if c[0] == "POST"])
    def test_create_draft_dry_run_no_calls(s):
        gh = Gh(); r = C.execute(rq("release.create_draft", s.cd()), True, gh); s.assertEqual(r["status"], "dry_run"); s.assertEqual(gh.calls, [])
    def test_upload_to_draft_returns_id_size_sha_and_checks_download(s):
        C.UPLOAD = lambda repo, rid, name, path: (201, dict(id=500, size=8, state="uploaded", digest="sha256:" + s.sha)); C.DOWNLOAD = lambda repo, aid: (s.sha, 8)
        r = C.execute(rq("release.asset_upload", dict(release_id=77, file=s.f)), False, Gh(rel=dict(id=77, draft=True, assets=[])))
        s.assertEqual(r["status"], "done"); d = r["detail"]; s.assertEqual((d["asset_id"], d["size"], d["sha256"], d["verified_download"], d["api_digest_matches"], d["name"]), (500, 8, s.sha, True, True, "a.zip"))
    def test_upload_refuses_published_release(s):
        C.UPLOAD = lambda *a: s.fail("must not upload")
        r = C.execute(rq("release.asset_upload", dict(release_id=77, file=s.f)), False, Gh(rel=dict(id=77, draft=False, assets=[])))
        s.assertEqual(r["status"], "failed"); s.assertIn("not a draft", r["detail"]["error"])
    def test_upload_download_back_mismatch_fails(s):
        C.UPLOAD = lambda *a: (201, dict(id=500, size=8)); C.DOWNLOAD = lambda repo, aid: ("0" * 64, 8)
        r = C.execute(rq("release.asset_upload", dict(release_id=77, file=s.f)), False, Gh(rel=dict(id=77, draft=True, assets=[])))
        s.assertEqual(r["status"], "failed"); s.assertIn("digest differs", r["detail"]["error"])
    def test_upload_same_name_same_content_noop_other_conflict(s):
        C.UPLOAD = lambda *a: s.fail("must not upload"); C.DOWNLOAD = lambda repo, aid: (s.sha, 8)
        rel = dict(id=77, draft=True, assets=[dict(id=500, name="a.zip", size=8, state="uploaded")])
        s.assertEqual(C.execute(rq("release.asset_upload", dict(release_id=77, file=s.f)), False, Gh(rel=rel))["status"], "noop")
        C.DOWNLOAD = lambda repo, aid: ("0" * 64, 8); s.assertEqual(C.execute(rq("release.asset_upload", dict(release_id=77, file=s.f)), False, Gh(rel=rel))["status"], "conflict")
    def test_upload_missing_file_fails(s):
        r = C.execute(rq("release.asset_upload", dict(release_id=77, file=s.d + "/none.zip")), False, Gh(rel=dict(id=77, draft=True))); s.assertEqual(r["status"], "failed")
if __name__ == "__main__": unittest.main()
