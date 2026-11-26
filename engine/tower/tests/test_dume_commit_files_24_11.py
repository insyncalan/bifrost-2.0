"""tests for the Dum-E git.commit.files op (24-11): fake gh transport only, no GitHub, no NATS."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]; SHA = "e" * 40; BR = "release-v1.3.10"
class Fake:
    def __init__(self, ref_exists=False, ref_sha="a" * 40): self.calls = []; self.ref_exists = ref_exists; self.ref_sha = ref_sha
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and "/git/ref/" in path:
            if self.ref_exists: return 200, dict(ref="refs/heads/" + BR, object=dict(sha=self.ref_sha))
            raise C.Fatal(404, "HTTP 404 Not Found")
        if method == "GET" and "/git/commits/" in path: return 200, dict(sha=SHA, tree=dict(sha="t" * 40))
        if path.endswith("/git/blobs"): return 201, dict(sha="b%039d" % len(self.calls))
        if path.endswith("/git/trees"): return 201, dict(sha="7" * 40)
        if path.endswith("/git/commits"): return 201, dict(sha="c" * 40)
        if path.endswith("/git/refs"): return 201, dict(ref=body["ref"])
        if method == "PATCH" and "/git/refs/heads/" in path: return 200, dict(ref="refs/heads/" + BR)
        raise AssertionError((method, path))
class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.msg = self.d + "/m.txt"; open(self.msg, "w").write("Release 1.3.10 version, notes and hand-check sheet\n")
        self.f1 = self.d + "/a.py"; open(self.f1, "w").write('__version__ = "1.3.10"\n')
        self.f2 = self.d + "/n.md"; open(self.f2, "w").write("notes\n")
    def pl(self, **kw):
        p = dict(base_sha=SHA, branch=BR, message_file=self.msg, files={"src/clark/__init__.py": self.f1, "dev/release-notes/1.3.10-plain.md": self.f2}); p.update(kw); return p
    def rq(self, payload=None, who="wanda", repo="code"):
        return Q.validate(Q.request("git.commit.files", repo, "", payload or self.pl(), who, "release commit", None))
    def bad(self, **kw):
        with self.assertRaises(Q.Invalid): self.rq(self.pl(**kw))
    def test_allow_list(self):
        self.assertIn("git.commit.files", Q.OPS)
        for who in ("jarvis", "wanda"): self.rq(who=who)
        for who in ("cap", "banner", "romanoff", "tower", "friday", "lang", "stark"):
            with self.assertRaises(Q.Invalid): self.rq(who=who)
    def test_repo_code_only(self):
        for repo in ("plan", "shield"):
            with self.assertRaises(Q.Invalid): self.rq(repo=repo)
    def test_branch_regex(self):
        for b in ("main", "release-v1.3", "release-v1.3.10.1", "release-v1.3.x", "x/release-v1.3.10", "release-v1.3.10\n", "cut-v1.3.10-rc2", "refs/heads/release-v1.3.10", "release-v1.3.10/x", ""): self.bad(branch=b)
        self.rq(self.pl(branch="release-v1.3.10"))
    def test_base_sha(self):
        for s in ("abc", "E" * 40, "e" * 39, "e" * 41, "main", "", None): self.bad(base_sha=s)
    def test_path_allow_list(self):
        for k in (".github/workflows/tests.yml", "src/clark/other.py", "../src/clark/__init__.py", "src/../README.md", "/README.md", "dev/release-notes/1.3.9-plain.md", "dev/handchecks/1.3.9-sheet.md", "docs/README.md", "dev/release-notes/1.3.10-plain.md/../../../x", "main.py"): self.bad(files={k: self.f1})
        ok = {"src/clark/__init__.py": self.f1, "README.md": self.f1, "docs/zip/README.md": self.f1, "dev/release-notes/1.3.10-plain.md": self.f2, "dev/handchecks/1.3.10-sheet.md": self.f2}
        self.rq(self.pl(files=ok))
    def test_files_shape_and_count(self):
        self.bad(files={}); self.bad(files="x"); self.bad(files={"README.md": "relative.md"}); self.bad(files={"README.md": "/a/../b"}); self.bad(files={"README.md": 5})
    def test_message_path_and_keys(self):
        self.bad(message_file="rel.txt"); self.bad(message_file="/a/../b"); self.bad(extra=1); self.bad(author="x")
    def test_commit_flow_live(self):
        f = Fake(); r = C.execute(self.rq(), False, f); self.assertEqual(r["status"], "done", r)
        d = r["detail"]; self.assertEqual((d["commit_sha"], d["branch"], d["parent"]), ("c" * 40, BR, SHA))
        kinds = [(m, p.split("/git/")[-1].split("/")[0]) for m, p, b in f.calls]
        self.assertEqual(kinds, [("GET", "ref"), ("GET", "commits"), ("POST", "blobs"), ("POST", "blobs"), ("POST", "trees"), ("POST", "commits"), ("POST", "refs")])
        post = {p.split("/git/")[-1]: b for m, p, b in f.calls if m == "POST" and not p.endswith("blobs")}
        self.assertEqual(post["trees"]["base_tree"], "t" * 40); self.assertEqual(post["commits"]["parents"], [SHA]); self.assertEqual(post["refs"], dict(ref="refs/heads/" + BR, sha="c" * 40))
        self.assertTrue(all(m == "POST" or m == "GET" for m, p, b in f.calls)); self.assertFalse(any("main" in p.split("/git/")[-1] for m, p, b in f.calls))
    def test_ref_exists_refused(self):
        f = Fake(ref_exists=True); r = C.execute(self.rq(), False, f); self.assertEqual(r["status"], "conflict")
        self.assertFalse([c for c in f.calls if c[0] != "GET"])
    def test_update_fast_forward_non_force(self):
        f = Fake(ref_exists=True, ref_sha=SHA); r = C.execute(self.rq(self.pl(update=True)), False, f); self.assertEqual(r["status"], "done", r)
        w = [c for c in f.calls if c[0] in ("PATCH", "DELETE") or (c[0] == "POST" and c[1].endswith("/git/refs"))]
        self.assertEqual(len(w), 1); self.assertEqual(w[0][0], "PATCH"); self.assertTrue(w[0][1].endswith("/git/refs/heads/" + BR)); self.assertEqual(w[0][2], dict(sha="c" * 40, force=False))
        post = {p.split("/git/")[-1]: b for m, p, b in f.calls if m == "POST" and not p.endswith("blobs")}; self.assertEqual(post["commits"]["parents"], [SHA])
    def test_update_refused_when_head_moved_or_missing(self):
        f = Fake(ref_exists=True, ref_sha="d" * 40); r = C.execute(self.rq(self.pl(update=True)), False, f); self.assertEqual(r["status"], "conflict"); self.assertFalse([c for c in f.calls if c[0] != "GET"])
        f = Fake(ref_exists=False); r = C.execute(self.rq(self.pl(update=True)), False, f); self.assertEqual(r["status"], "conflict"); self.assertFalse([c for c in f.calls if c[0] != "GET"])
    def test_update_payload_validation(self):
        for v in (False, "yes", 1, None): self.bad(update=v)
        for b in ("main", "release-v1.3", "cut-v1.3.10-rc2"): self.bad(update=True, branch=b)
        self.bad(update=True, files={".github/workflows/tests.yml": self.f1}); self.bad(update=True, files={"src/clark/other.py": self.f1})
    def test_dry_mode_no_writes(self):
        f = Fake(); r = C.execute(self.rq(), True, f); self.assertEqual(r["status"], "dry_run")
        self.assertFalse([c for c in f.calls if c[0] != "GET"]); self.assertEqual(f.calls, [])
    def test_size_cap_and_names(self):
        open(self.f2, "w").write("x" * 200001); f = Fake(); r = C.execute(self.rq(), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual([c for c in f.calls if c[0] == "POST"], [])
        open(self.f2, "w").write("x" * 200000); open(self.msg, "w").write("Release\n\nCo-Authored-By: Someone <a@b>\n")
        f = Fake(); r = C.execute(self.rq(), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual(f.calls, [])
    def test_at_name_in_message(self):
        with open(self.msg, "w") as fh: fh.write("Release thanks @someone\n")
        f = Fake(); r = C.execute(self.rq(), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual(f.calls, [])
    def test_missing_source_fails_before_any_call(self):
        f = Fake(); r = C.execute(self.rq(self.pl(files={"README.md": self.d + "/nope.md"})), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual(f.calls, [])
    def test_not_a_batch_step(self):
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("batch", "code", "", dict(steps=[dict(op="git.commit.files", payload=self.pl())]), "wanda", "x", None))
if __name__ == "__main__": unittest.main()
