"""Row 2272: stop_report.py puts `wt=<path:head,...>` (every worktree of the session repo, one `git worktree list --porcelain`) into the fingerprint.
Base file: the pinned live tower hook tower-patch/fixtures/stop_report.live-a9ccdc52.py (sha256 checked) with tower-patch/stop_report_wt_heads.patch applied to a temp copy with `patch -p1`.
The live hook is never edited. Tmp git repos, gh absent (shutil.which patched to None), STOP_REPORT_SAY is a stub script, no network, no cron, no say.sh, nothing written outside a temp directory.
It needs the `patch` and `git` programs (a missing one is an error, never a skip)."""
import hashlib, importlib.util, io, json, os, shutil, stat, subprocess, sys, tempfile, unittest
from unittest import mock
HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch")
LIVE = os.path.join(TP, "fixtures", "stop_report.live-a9ccdc52.py"); PATCH = os.path.join(TP, "stop_report_wt_heads.patch")
LIVE_SHA = "a9ccdc5284454c240bf1f612424bfcb9233decc3ee4e5fe7069d262da56ac9eb"
HEX40 = "[0-9a-f]{40}"
def git(cwd, *a):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"] + list(a), cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        assert hashlib.sha256(open(LIVE, "rb").read()).hexdigest() == LIVE_SHA
        os.makedirs(os.path.join(c.tmp, "hooks")); dst = os.path.join(c.tmp, "hooks", "stop_report.py"); shutil.copy(LIVE, dst)
        r = subprocess.run(["patch", "-p1", "-i", os.path.abspath(PATCH)], cwd=c.tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        sp = importlib.util.spec_from_file_location("stop_report_wt", dst); c.M = importlib.util.module_from_spec(sp); sp.loader.exec_module(c.M)
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, ignore_errors=True)
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.A = os.path.join(self.d, "A"); os.makedirs(self.A); git(self.A, "init", "-q", "-b", "main"); git(self.A, "commit", "-q", "--allow-empty", "-m", "c0")
        self.home = os.path.join(self.d, "home"); os.makedirs(self.home); self.log = os.path.join(self.d, "say.log")
        stub = os.path.join(self.d, "say.sh"); open(stub, "w").write('#!/bin/sh\necho "$1" >> "%s"\n' % self.log); os.chmod(stub, os.stat(stub).st_mode | stat.S_IXUSR)
        self.env = {"STOP_REPORT_HOME": self.home, "HOME": self.home, "STOP_REPORT_WHO": "tower", "STOP_REPORT_SAY": stub}
    def wt(self, name, detach=False):
        p = os.path.join(self.d, name); git(self.A, "worktree", "add", "-q", "--detach", p) if detach else git(self.A, "worktree", "add", "-q", "-b", "b" + str(abs(hash(name))), p); return p
    def stop(self, cwd, now, run=None):
        """one Stop hook run in-process; (exit code, stdout)"""
        out = io.StringIO(); self.M.START = __import__("time").time()
        with mock.patch.dict(os.environ, dict(self.env, STOP_REPORT_NOW=str(now))), mock.patch.object(self.M.shutil, "which", return_value=None), \
             mock.patch.object(sys, "stdin", io.StringIO(json.dumps({"cwd": cwd, "hook_event_name": "Stop"}))), mock.patch.object(sys, "stdout", out), \
             mock.patch.object(self.M, "run", run or self.M.run):
            code = 0
            try: self.M.main([])
            except SystemExit as e: code = e.code or 0
        return code, out.getvalue()
    def fp(self): return json.load(open(os.path.join(self.home, "tower.json")))["fp"]
    def sends(self): return len(open(self.log).read().split()) if os.path.exists(self.log) else 0
    def test_wt_heads_lists_every_worktree_sorted(self):
        self.assertEqual(len(self.M.wt_heads(self.A)), 1)
        B = self.wt("B"); odd = self.wt("a:b c")
        git(B, "commit", "-q", "--allow-empty", "-m", "c1")
        r = self.M.wt_heads(self.A); self.assertEqual(len(r), 3); self.assertEqual(r, sorted(r))
        for e in r: self.assertRegex(e, ":" + HEX40 + "$")
        self.assertIn(os.path.realpath(odd) + ":" + git(odd, "rev-parse", "HEAD"), r)   # path with ':' and a space kept whole
        self.assertIn(os.path.realpath(B) + ":" + git(B, "rev-parse", "HEAD"), r)
        self.assertEqual(len(set(e[-40:] for e in r)), 2)   # the second commit adds a different head
    def test_commit_in_other_worktree_changes_the_fingerprint(self):
        B = self.wt("B"); self.stop(self.A, 1000); f1 = self.fp(); self.assertIn("wt=", f1)
        self.stop(self.A, 2000); self.assertEqual(self.fp(), f1)   # nothing changed
        git(B, "commit", "-q", "--allow-empty", "-m", "c1"); self.stop(self.A, 3000); f2 = self.fp()
        self.assertNotEqual(f1, f2); self.assertIn("wt=", f2); self.assertEqual(f1.split("|")[0], f2.split("|")[0])   # cwd head unchanged
    def test_detached_head_in_other_worktree_changes_the_fingerprint(self):
        B = self.wt("B", detach=True); self.stop(self.A, 1000); f1 = self.fp()
        git(B, "commit", "-q", "--allow-empty", "-m", "c1"); sha = git(B, "rev-parse", "HEAD"); self.stop(self.A, 3000); f2 = self.fp()
        self.assertNotEqual(f1, f2); self.assertIn(os.path.realpath(B) + ":" + sha, f2)
        for f in (f1, f2): self.assertEqual(f.split("|")[2], "notchecked")   # PR part: gh absent
    def test_gate_window_and_unchanged_fp_still_hold(self):
        B = self.wt("B"); self.stop(self.A, 1000); self.assertEqual(self.sends(), 2)   # first run: no state, sends to both leads
        n0 = self.sends(); git(B, "commit", "-q", "--allow-empty", "-m", "c1")
        self.stop(self.A, 1050); self.assertEqual(self.sends() - n0, 0)       # changed fp inside 120 s
        self.stop(self.A, 1200); self.assertEqual(self.sends() - n0, 2)       # after 120 s: 1 per lead
        self.stop(self.A, 1400); self.assertEqual(self.sends() - n0, 2)       # unchanged fp
    def test_git_failure_is_notchecked_and_exits_zero(self):
        real = self.M.run
        def run(cmd, *a, **k):
            if cmd[:3] == ["git", "worktree", "list"]: raise RuntimeError("deadline")
            return real(cmd, *a, **k)
        code, out = self.stop(self.A, 1000, run=run); self.assertEqual((code, out), (0, ""))
        f = self.fp(); self.assertIn("wt=notchecked", f); self.assertEqual(f.split("|")[0], git(self.A, "rev-parse", "HEAD")); self.assertEqual(f.split("|")[2], "notchecked")
if __name__ == "__main__": unittest.main()
