"""tests for the Dum-E branch.push op (25-11): fake gh transport and fake git, no GitHub, no NATS, no real push."""
import io, json, os, shutil, sys, tempfile, unittest, contextlib
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]; HEAD = "a" * 40; OTHER = "b" * 40; TOKEN = "ghp_SECRETTOKEN1234567890"
class FakeGH:
    def __init__(self, default="main"): self.calls = []; self.default = default
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body)); return 200, dict(default_branch=self.default)
class FakeGit:
    """records every git call; remote = sha of refs/heads/<branch> on the 'remote'; bundle_head = what the bundle holds"""
    def __init__(self, remote="", bundle_head=HEAD, push_ok=True, push_err=""):
        self.calls = []; self.remote = remote; self.bundle_head = bundle_head; self.push_ok = push_ok; self.push_err = push_err; self.branch = ""
    def __call__(self, args):
        self.calls.append(list(args)); a = " ".join(args)
        if "ls-remote" in args: return 0, ("%s\trefs/heads/%s\n" % (self.remote, self.branch) if self.remote else ""), ""
        if "rev-parse" in args: return 0, self.bundle_head + "\n", ""
        if "push" in args:
            if not self.push_ok: return 1, "", self.push_err
            self.remote = self.bundle_head; return 0, "", ""
        return 0, "", ""
    def verbs(self): return [next((x for x in c if x in ("init", "fetch", "ls-remote", "rev-parse", "push")), "?") for c in self.calls]
class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bptest-"); self.oldST = Q.ST; Q.ST = self.tmp
        os.makedirs(self.tmp + "/bundles"); self.bundle = self.tmp + "/bundles/b.bundle"; open(self.bundle, "w").close()
    def tearDown(self): Q.ST = self.oldST; shutil.rmtree(self.tmp, ignore_errors=True)
    def rq(self, who="jarvis", branch="feat/x-1", bundle=None, head=HEAD, repo=None, payload=None):
        pl = payload if payload is not None else dict(bundle=bundle or self.bundle, head=head)
        return Q.validate(Q.request("branch.push", repo or CODE, branch, pl, who, "push", None))
    def run_op(self, req=None, git=None, gh=None, dry=False):
        git = git or FakeGit(); git.branch = (req or self.rq())["target"]
        return C.execute(req or self.rq(), dry, gh or FakeGH(), git=git), git
    def test_listed_and_roles(self):
        self.assertIn("branch.push", Q.OPS)
        for who in ("jarvis", "wanda"): self.rq(who)
        for who in ("cap", "banner", "stark", "romanoff", "friday", "tower", "lang", "hill", "keeper"):
            with self.assertRaises(Q.Invalid): self.rq(who)
    def test_refuse_main_master_default_and_force_like(self):
        for b in ("main", "master", "MAIN", "HEAD", "refs/heads/x", "-f", "--force", "+feat", "a..b", "a b", "a;b", "feat/", "x.lock", "", "a:b", "a*b"):
            with self.assertRaises(Q.Invalid, msg=b): self.rq(branch=b)
    def test_default_branch_other_than_main_refused_by_consumer(self):
        r, g = self.run_op(self.rq(branch="trunk"), gh=FakeGH(default="trunk"))
        self.assertEqual(r["status"], "failed"); self.assertIn("default branch", r["detail"]["error"]); self.assertNotIn("push", g.verbs())
    def test_repo_payload_bundle_head_refused(self):
        with self.assertRaises(Q.Invalid): self.rq(repo=Q.REPOS["plan"])
        with self.assertRaises(Q.Invalid): self.rq(payload=dict(bundle=self.bundle, head=HEAD, force=True))
        with self.assertRaises(Q.Invalid): self.rq(bundle="/etc/passwd")
        with self.assertRaises(Q.Invalid): self.rq(bundle=self.tmp + "/bundles/none.bundle")
        with self.assertRaises(Q.Invalid): self.rq(bundle=self.tmp + "/bundles/../../etc/hosts")
        for h in ("abc", "A" * 40, "a" * 39, "a" * 41, ""):
            with self.assertRaises(Q.Invalid, msg=h): self.rq(head=h)
    def test_bundle_symlink_out_refused(self):
        os.symlink("/etc/hosts", self.tmp + "/bundles/link.bundle")
        with self.assertRaises(Q.Invalid): self.rq(bundle=self.tmp + "/bundles/link.bundle")
    def test_head_mismatch_refused_no_push(self):
        r, g = self.run_op(git=FakeGit(bundle_head=OTHER))
        self.assertEqual(r["status"], "failed"); self.assertIn("expected", r["detail"]["error"]); self.assertNotIn("push", g.verbs())
    def test_noop_when_remote_equal(self):
        r, g = self.run_op(git=FakeGit(remote=HEAD))
        self.assertEqual(r["status"], "noop"); self.assertEqual(g.verbs(), ["ls-remote"])
    def test_success_path_plain_push_never_force(self):
        r, g = self.run_op(git=FakeGit(remote=""))
        self.assertEqual(r["status"], "done"); self.assertEqual(r["detail"]["remote_head"], HEAD)
        self.assertEqual(g.verbs(), ["ls-remote", "init", "fetch", "rev-parse", "push", "ls-remote"])
        push = [c for c in g.calls if "push" in c][0]; blob = " ".join(" ".join(c) for c in g.calls)
        for bad in ("--force", "-f ", "--force-with-lease", "+refs", "--mirror", "--delete"): self.assertNotIn(bad, blob)
        self.assertIn("credential.helper=!gh auth git-credential", push); self.assertTrue(push[-1].startswith("refs/heads/feat/x-1:refs/heads/feat/x-1"))
    def test_retry_with_new_key_is_noop_after_success(self):
        g = FakeGit(); r1, _ = self.run_op(git=g); g.calls = []
        r2 = C.execute(Q.validate(Q.request("branch.push", CODE, "feat/x-1", dict(bundle=self.bundle, head=HEAD), "jarvis", "retry", "newkey2")), False, FakeGH(), git=g)
        self.assertEqual((r1["status"], r2["status"]), ("done", "noop")); self.assertNotIn("push", g.verbs())
    def test_remote_mismatch_after_push_fails(self):
        class G(FakeGit):
            def __call__(s, args):
                rc, o, e = FakeGit.__call__(s, args)
                if "push" in args: s.remote = OTHER
                return rc, o, e
        r, g = self.run_op(git=G()); self.assertEqual(r["status"], "failed"); self.assertIn("after the push", r["detail"]["error"])
    def test_rejected_push_fails_and_hides_token(self):
        g = FakeGit(push_ok=False, push_err="remote: rejected https://x-access-token:%s@github.com/insyncalan/clark.git %s non-fast-forward" % (TOKEN, TOKEN))
        r, _ = self.run_op(git=g); self.assertEqual(r["status"], "failed")
        self.assertNotIn(TOKEN, json.dumps(r)); self.assertNotIn("SECRETTOKEN", json.dumps(r))
    def test_no_token_in_calls_log_or_output(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            r, g = self.run_op(git=FakeGit(push_ok=False, push_err="fatal: " + TOKEN))
        self.assertNotIn(TOKEN, buf.getvalue()); self.assertNotIn(TOKEN, json.dumps(r)); self.assertNotIn("ghp_", json.dumps(g.calls))
        self.assertEqual(C.bp_redact("a " + TOKEN + " https://u:p@github.com/x"), "a *** https://***@github.com/x")
    def test_dry_no_git_effects(self):
        r, g = self.run_op(dry=True); self.assertEqual(g.calls, []); self.assertEqual(r["status"], "dry_run")
if __name__ == "__main__": unittest.main()
