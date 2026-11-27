"""27-11: Dum-E ops release.publish (WRITE: publish an existing DRAFT as a full release) and run.artifact.download (READ: a run artifact zip unpacked on the tower).
Fakes only: no GitHub, no NATS, no network. The code under test is the one in this repo (engine/tower), not the live tower copy.
Run: cd engine/tower && python3 -W ignore -m unittest tests.test_dume_publish_artifact_27_11"""
import io, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
NOALLOW = "/nonexistent"
def rq(op, payload, by="wanda", target=""): return Q.validate(Q.request(op, CODE, target, payload, by, "t"))
class Gh:
    """fake transport: records every call; releases is the answer of GET releases, artifacts of GET runs/N/artifacts"""
    def __init__(s, releases=None, artifacts=None): s.calls, s.releases, s.artifacts = [], releases or [], artifacts or []
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        if method == "GET" and "/releases?" in path: return 200, s.releases
        if method == "GET" and "/artifacts?" in path: return 200, dict(total_count=len(s.artifacts), artifacts=s.artifacts)
        if method == "PATCH" and "/releases/" in path: return 200, dict(id=int(path.rsplit("/", 1)[1]), draft=body["draft"], prerelease=body["prerelease"], html_url="u")
        raise AssertionError("unexpected call %s %s" % (method, path))
    def patches(s): return [c for c in s.calls if c[0] == "PATCH"]
def rel(tag="v1.4.0", draft=True, prerelease=False, id=41): return dict(id=id, tag_name=tag, draft=draft, prerelease=prerelease, html_url="u")
def zip_bytes(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, data in members: z.writestr(n, data)
    return b.getvalue()
class T(unittest.TestCase):
    def setUp(s):
        s.d = tempfile.mkdtemp(); s.dest = s.d + "/out"; s.old = C.ARTIFACT_DOWNLOAD if hasattr(C, "ARTIFACT_DOWNLOAD") else None
        s.root = getattr(Q, "ARTIFACT_ROOT", None); Q.ARTIFACT_ROOT = s.d      # the one folder downloads may land in; the real one is ~/wo/state/releases
    def tearDown(s):
        Q.ARTIFACT_ROOT = s.root
        if s.old is not None: C.ARTIFACT_DOWNLOAD = s.old
    def pub(s, **k): return dict(dict(tag="v1.4.0", prerelease=False), **k)
    def art(s, members, name="release-v1.4.0"):
        data = zip_bytes(members)
        def dl(repo, artifact_id, path):
            open(path, "wb").write(data); return len(data)
        C.ARTIFACT_DOWNLOAD = dl
        return Gh(artifacts=[dict(id=9, name=name, expired=False, size_in_bytes=len(data))])
    def dl(s, **k): return dict(dict(run_id=77, name="release-v1.4.0", dest_dir=s.dest), **k)

    def test_publish_validation_refuses_prerelease_true_and_bad_tag(s):
        rq("release.publish", s.pub())
        for pl in (s.pub(prerelease=True), s.pub(prerelease="no"), s.pub(prerelease=None), s.pub(tag="../x"), s.pub(tag=""), s.pub(tag="a b"), s.pub(draft=False), s.pub(title="x"), {}):
            with s.assertRaises(Q.Invalid): rq("release.publish", pl)
    def test_allow_lists_publish_like_draft_download_like_upload(s):
        s.assertIn("release.publish", Q.OPS); s.assertIn("run.artifact.download", Q.OPS)
        s.assertEqual(Q.ALLOW_DEFAULT["release.publish"], Q.ALLOW_DEFAULT["release.create_draft"])
        s.assertEqual(Q.ALLOW_DEFAULT["run.artifact.download"], Q.ALLOW_DEFAULT["release.asset_upload"])
        for op in ("release.publish", "run.artifact.download"):
            s.assertTrue(Q.allowed(op, "jarvis", NOALLOW)); s.assertTrue(Q.allowed(op, "wanda", NOALLOW)); s.assertFalse(Q.allowed(op, "cap", NOALLOW))
        with s.assertRaises(Q.Invalid): rq("release.publish", s.pub(), by="cap")
    def test_publish_draft_sends_exactly_one_patch_draft_false_prerelease_false(s):
        gh = Gh(releases=[rel(), rel("v1.3.9", draft=False, id=3)]); r = C.execute(rq("release.publish", s.pub()), False, gh)
        s.assertEqual(r["status"], "done"); s.assertEqual((r["detail"]["release_id"], r["detail"]["draft"]), (41, False))
        s.assertEqual(gh.patches(), [("PATCH", "repos/%s/releases/41" % CODE, {"draft": False, "prerelease": False})])
        s.assertEqual([c for c in gh.calls if c[0] not in ("GET", "PATCH")], [])
    def test_publish_already_published_is_noop_without_patch(s):
        gh = Gh(releases=[rel(draft=False, id=40)]); r = C.execute(rq("release.publish", s.pub()), False, gh)
        s.assertEqual((r["status"], r["detail"]["release_id"]), ("noop", 40)); s.assertEqual(gh.patches(), [])
    def test_publish_no_release_or_prerelease_fails_without_patch(s):
        for rels, why in (([rel("v9.9.9")], "no release"), ([rel(prerelease=True)], "pre-release"), ([rel(draft=False, prerelease=True)], "pre-release")):
            gh = Gh(releases=rels); r = C.execute(rq("release.publish", s.pub()), False, gh)
            s.assertEqual(r["status"], "failed"); s.assertIn(why, r["detail"]["error"]); s.assertEqual(gh.patches(), [])
    def test_publish_refused_inside_a_batch(s):
        with s.assertRaises(Q.Invalid): Q.validate(Q.request("batch", CODE, "", dict(steps=[dict(op="release.publish", payload=s.pub())]), "wanda", "t"))
    def test_artifact_download_unpacks_files_and_reports_names_and_sizes(s):
        gh = s.art([("clark-1.4.0-mac.zip", b"abc"), ("sub/notes.txt", b"hello")]); r = C.execute(rq("run.artifact.download", s.dl()), False, gh)
        s.assertEqual(r["status"], "done"); s.assertEqual(sorted((f["name"], f["size"]) for f in r["detail"]["files"]), [("clark-1.4.0-mac.zip", 3), ("sub/notes.txt", 5)])
        s.assertEqual(open(s.dest + "/clark-1.4.0-mac.zip", "rb").read(), b"abc"); s.assertEqual(open(s.dest + "/sub/notes.txt", "rb").read(), b"hello")
        s.assertEqual([c for c in gh.calls if c[0] != "GET"], [])
    def test_artifact_download_zip_slip_refused_nothing_written(s):
        os.makedirs(s.dest); gh = s.art([("ok.txt", b"x"), ("../evil.txt", b"x")]); r = C.execute(rq("run.artifact.download", s.dl()), False, gh)
        s.assertEqual(r["status"], "failed"); s.assertIn("leaves", r["detail"]["error"])
        s.assertFalse(os.path.exists(s.d + "/evil.txt")); s.assertEqual(os.listdir(s.dest), [])
    def test_artifact_download_unknown_or_expired_name_fails_without_download(s):
        C.ARTIFACT_DOWNLOAD = lambda *a: s.fail("must not download")
        for arts in ([dict(id=9, name="other", expired=False, size_in_bytes=1)], [dict(id=9, name="release-v1.4.0", expired=True, size_in_bytes=1)], []):
            r = C.execute(rq("run.artifact.download", s.dl()), False, Gh(artifacts=arts)); s.assertEqual(r["status"], "failed"); s.assertIn("artifact", r["detail"]["error"])
    def test_artifact_download_validation(s):
        rq("run.artifact.download", s.dl())
        for pl in (s.dl(name="a/b"), s.dl(name="..\\x"), s.dl(name=""), s.dl(run_id="7"), s.dl(run_id=0), s.dl(run_id=True), s.dl(dest_dir="rel/dir"), s.dl(dest_dir="/a/../b"), s.dl(extra=1)):
            with s.assertRaises(Q.Invalid): rq("run.artifact.download", pl)
    def test_artifact_download_dest_must_sit_under_the_one_releases_folder(s):
        """Found in the read of 9e42e37: any absolute dest_dir was accepted (a key folder, a cron folder, /)."""
        s.assertEqual(s.root, os.path.expanduser("~/wo/state/releases"))
        rq("run.artifact.download", s.dl()); rq("run.artifact.download", s.dl(dest_dir=s.d))
        os.symlink("/etc", s.d + "/way-out")
        for bad in (os.path.expanduser("~/.ssh"), "/etc/cron.d", "/", os.path.dirname(s.d), s.d + "-beside", s.d + "/way-out/x"):
            with s.assertRaises(Q.Invalid, msg=bad): rq("run.artifact.download", s.dl(dest_dir=bad))
    def test_artifact_download_never_replaces_a_different_existing_file(s):
        """Found in the read of 9e42e37: an existing file was overwritten silently. A different file refuses the whole download; an identical one is fine."""
        os.makedirs(s.dest); open(s.dest + "/b.txt", "wb").write(b"mine")
        r = C.execute(rq("run.artifact.download", s.dl()), False, s.art([("a.txt", b"new"), ("b.txt", b"theirs")]))
        s.assertEqual(r["status"], "failed"); s.assertIn("b.txt", r["detail"]["error"])
        s.assertEqual((os.listdir(s.dest), open(s.dest + "/b.txt", "rb").read()), (["b.txt"], b"mine"))
        r = C.execute(rq("run.artifact.download", s.dl()), False, s.art([("a.txt", b"new"), ("b.txt", b"mine")]))
        s.assertEqual((r["status"], sorted(os.listdir(s.dest))), ("done", ["a.txt", "b.txt"]))

if __name__ == "__main__": unittest.main()
