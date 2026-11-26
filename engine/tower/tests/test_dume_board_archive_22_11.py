"""board.archive Dum-E op (23-11): archive the project #3 item of an issue. Stubs only: fake gh transport, no GitHub, no NATS."""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
PLAN = Q.REPOS["plan"]
def rq(target="1360", payload=None, by="jarvis"): return Q.validate(Q.request("board.archive", PLAN, target, payload if payload is not None else {"project": 3}, by))
def node(archived, num=3): return dict(id="PVTI_x", isArchived=archived, project=dict(id="PVT_p", number=num))
class Gh:
    def __init__(s, issue="ok", archived=False, num=3): s.issue, s.archived, s.num, s.calls = issue, archived, num, []
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        if "archiveProjectV2Item" in body["query"]: return 200, {"data": {"archiveProjectV2Item": {"item": {"id": "PVTI_x", "isArchived": True}}}}
        return 200, {"data": {"repository": {"issue": None if s.issue is None else {"id": "I_1", "projectItems": {"nodes": [node(s.archived, s.num)]}}}}}
class T(unittest.TestCase):
    def test_archives_item(self):
        gh = Gh(); r = C.execute(rq(), False, gh); self.assertEqual(r["status"], "done"); self.assertTrue(r["detail"]["archived"])
        m = gh.calls[-1]; self.assertEqual((m[0], m[1]), ("POST", "graphql")); self.assertEqual(m[2]["variables"], {"p": "PVT_p", "i": "PVTI_x"}); self.assertEqual(len(gh.calls), 2)
        self.assertEqual(gh.calls[0][2]["variables"], {"o": "insyncalan", "r": "clark-plan", "n": 1360}); self.assertIsNone(C.ledger_row(rq()) and None)
    def test_already_archived_is_noop(self):
        gh = Gh(archived=True); r = C.execute(rq(), False, gh); self.assertEqual(r["status"], "noop"); self.assertEqual(len(gh.calls), 1)
    def test_unknown_issue_refused(self):
        gh = Gh(issue=None); r = C.execute(rq("999999"), False, gh); self.assertEqual(r["status"], "failed"); self.assertIn("not found", r["detail"]["error"]); self.assertEqual(len(gh.calls), 1)
    def test_issue_not_on_project_refused(self):
        r = C.execute(rq(), False, Gh(num=7)); self.assertEqual(r["status"], "failed"); self.assertIn("no item in project 3", r["detail"]["error"])
    def test_requester_not_allowed(self):
        for who in ("romanoff", "cap", "stranger"):
            with self.assertRaises(Q.Invalid): rq(by=who)
        rq(by="wanda"); self.assertEqual(Q.ALLOW_DEFAULT["board.archive"], ("jarvis", "wanda"))
        with open(os.path.join(os.path.expanduser("~"), "wo", "state", "dume-allow.json")) as f: self.assertEqual(json.load(f)["board.archive"], ["jarvis", "wanda"])
    def test_bad_payload_refused(self):
        for bad in ({"project": 0}, {"project": "3"}, {"x": 1}, {"dry_run": False}):
            with self.assertRaises(Q.Invalid): rq(payload=bad)
        with self.assertRaises(Q.Invalid): rq(target="abc")
    def test_dry_run_does_not_call_gh(self):
        gh = Gh(); r = C.execute(rq(), True, gh); self.assertEqual(r["status"], "dry_run"); self.assertEqual(gh.calls, [])
    def test_payload_dry_run_reads_but_never_mutates(self):
        gh = Gh(); r = C.execute(rq(payload={"project": 3, "dry_run": True}), False, gh)
        self.assertEqual(r["status"], "done"); self.assertFalse(r["detail"]["archived"]); self.assertEqual(len(gh.calls), 1); self.assertNotIn("archiveProjectV2Item", gh.calls[0][2]["query"])
    def test_graphql_error_is_failed(self):
        r = C.execute(rq(), False, lambda m, p, b=None: (200, {"errors": [{"message": "boom"}]})); self.assertEqual(r["status"], "failed")
if __name__ == "__main__": unittest.main()
