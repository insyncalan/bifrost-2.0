"""tests for the Dum-E pr.retarget op (25-11): fake gh transport only, no GitHub, no NATS."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
class Fake:
    def __init__(self, state="open", base="team-banner-1252-p2b-r24", draft=False):
        self.calls = []; self.pr = dict(number=2343, state=state, draft=draft, base=dict(ref=base))
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "PATCH": self.pr["base"] = dict(ref=body["base"])
        return 200, dict(self.pr)
def rq(payload, who="jarvis", repo=None):
    return Q.validate(Q.request("pr.retarget", repo or CODE, 2343, payload, who, "retarget stack", None))
class T(unittest.TestCase):
    def test_listed_and_roles(self):
        self.assertIn("pr.retarget", Q.OPS)
        for who in ("jarvis", "wanda"): rq(dict(base="main"), who)
        for who in ("cap", "banner", "stark", "romanoff", "friday", "tower"):
            with self.assertRaises(Q.Invalid): rq(dict(base="main"), who)
    def test_refuse_base_not_main(self):
        for bad in ({}, dict(base="develop"), dict(base="Main"), dict(base=""), dict(base="main", x=1)):
            with self.assertRaises(Q.Invalid): rq(bad)
        f = Fake()
        r = C.execute(dict(key="k", op="pr.retarget", repo=CODE, target="2343", payload=dict(base="dev"), requester="jarvis"), False, f)
        self.assertEqual(r["status"], "failed"); self.assertEqual(f.calls, [])
    def test_repo_refused(self):
        with self.assertRaises(Q.Invalid): rq(dict(base="main"), repo=Q.REPOS["plan"])
    def run_op(self, f, dry=False):
        return C.execute(rq(dict(base="main")), dry, f)
    def test_already_main(self):
        f = Fake(base="main"); r = self.run_op(f)
        self.assertEqual(r["status"], "noop"); self.assertEqual(r["detail"]["result"], "already main")
        self.assertEqual([c[0] for c in f.calls], ["GET"])
    def test_success(self):
        f = Fake(draft=True); r = self.run_op(f)
        self.assertEqual(r["status"], "done"); self.assertEqual(r["detail"]["old_base"], "team-banner-1252-p2b-r24"); self.assertEqual(r["detail"]["new_base"], "main")
        self.assertEqual([c[0] for c in f.calls], ["GET", "PATCH", "GET"])
        self.assertEqual(f.calls[1], ("PATCH", "repos/%s/pulls/2343" % CODE, {"base": "main"}))
    def test_closed_refused(self):
        for st in ("closed", "merged"):
            f = Fake(state=st); r = self.run_op(f)
            self.assertEqual(r["status"], "failed"); self.assertIn("OPEN", r["detail"]["error"]); self.assertEqual([c[0] for c in f.calls], ["GET"])
    def test_dry_no_calls(self):
        f = Fake(); r = self.run_op(f, True); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
if __name__ == "__main__": unittest.main()
