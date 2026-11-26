"""tests for the Dum-E pr.ready op (25-11): fake gh transport only, no GitHub, no NATS."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
class Fake:
    def __init__(self, state="open", draft=True):
        self.calls = []; self.pr = dict(number=2368, node_id="PR_x", state=state, draft=draft)
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "POST" and path == "graphql": self.pr["draft"] = False; return 200, dict(data=dict(markPullRequestReadyForReview=dict(pullRequest=dict(isDraft=False))))
        return 200, dict(self.pr)
def rq(who="jarvis", repo=None, payload=None):
    return Q.validate(Q.request("pr.ready", repo or CODE, 2368, payload or {}, who, "ready for review", None))
class T(unittest.TestCase):
    def test_listed_and_roles(self):
        self.assertIn("pr.ready", Q.OPS)
        for who in ("jarvis", "wanda"): rq(who)
        for who in ("cap", "banner", "stark", "romanoff", "friday", "tower"):
            with self.assertRaises(Q.Invalid): rq(who)
    def test_allow_list_function_and_validate_dry(self):   # 25-11 10:35: the allow-list itself, no PR touched
        for who in ("jarvis", "wanda", "Jarvis"): self.assertTrue(Q.allowed("pr.ready", who))
        for who in ("cap", "banner", "stark", "lang", "romanoff", "friday", "hill", "tower", "keeper"): self.assertFalse(Q.allowed("pr.ready", who), who)
        self.assertEqual(rq("jarvis")["op"], "pr.ready"); self.assertEqual(rq("wanda")["op"], "pr.ready")
    def test_repo_and_payload_refused(self):
        with self.assertRaises(Q.Invalid): rq(repo=Q.REPOS["plan"])
        with self.assertRaises(Q.Invalid): rq(payload=dict(undo=True))
    def test_draft_ok(self):
        f = Fake(); r = C.execute(rq(), False, f)
        self.assertEqual(r["status"], "done"); self.assertEqual([c[0] for c in f.calls], ["GET", "POST", "GET"])
        self.assertIn("markPullRequestReadyForReview", f.calls[1][2]["query"]); self.assertEqual(f.calls[1][2]["variables"], {"id": "PR_x"})
        self.assertNotIn("ConvertPullRequestToDraft", f.calls[1][2]["query"])
    def test_not_draft_noop(self):
        f = Fake(draft=False); r = C.execute(rq(), False, f)
        self.assertEqual(r["status"], "noop"); self.assertEqual([c[0] for c in f.calls], ["GET"])
    def test_closed_refused(self):
        for st in ("closed", "merged"):
            f = Fake(state=st); r = C.execute(rq(), False, f)
            self.assertEqual(r["status"], "failed"); self.assertIn("OPEN", r["detail"]["error"]); self.assertEqual([c[0] for c in f.calls], ["GET"])
    def test_dry_no_calls(self):
        f = Fake(); r = C.execute(rq(), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
if __name__ == "__main__": unittest.main()
