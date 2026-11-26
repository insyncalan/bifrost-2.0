"""tests for the Dum-E ruleset.raw op (24-11): fake gh transport only, no GitHub, no NATS."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE, PLAN = Q.REPOS["code"], Q.REPOS["plan"]
RS = dict(id=77, name="main", enforcement="active", bypass_actors=[dict(actor_id=5, actor_type="Integration", bypass_mode="always")],
          rules=[dict(type="pull_request", parameters=dict(required_approving_review_count=1)), dict(type="required_status_checks", parameters=dict(strict_required_status_checks_policy=True, required_status_checks=[dict(context="lint", integration_id=15368)]))])
class Fake:
    def __init__(self): self.calls = []
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.startswith("repos/%s/rulesets/" % CODE): return 200, RS
        if path.startswith("repos/%s/rulesets?" % CODE): return 200, [dict(id=77, name="main")]
        return 200, {}
def rq(payload=None, who="jarvis", repo=CODE):
    return Q.validate(Q.request("ruleset.raw", repo, "", payload or {}, who, "read the raw ruleset", None))
class T(unittest.TestCase):
    def test_listed_and_allow(self):
        self.assertIn("ruleset.raw", Q.OPS)
        for who in ("jarvis", "wanda"): rq({}, who)
        for who in ("cap", "banner", "romanoff", "tower", "friday"):
            with self.assertRaises(Q.Invalid): rq({}, who)
    def test_repo_and_payload(self):
        with self.assertRaises(Q.Invalid): rq({}, repo=PLAN)
        for bad in (dict(x=1), dict(ruleset_id=0), dict(ruleset_id="7"), dict(ruleset_id=True)):
            with self.assertRaises(Q.Invalid): rq(bad)
        rq(dict(ruleset_id=77))
    def test_full_json_get_only(self):
        f = Fake(); r = C.execute(rq({}), False, f); self.assertEqual(r["status"], "done")
        self.assertEqual(r["detail"]["rulesets"][0]["bypass_actors"][0]["actor_id"], 5); self.assertEqual(r["detail"]["rulesets"][0]["rules"][0]["parameters"]["required_approving_review_count"], 1)
        self.assertTrue(all(c[0] == "GET" for c in f.calls))
    def test_by_id(self):
        f = Fake(); r = C.execute(rq(dict(ruleset_id=77)), False, f); self.assertEqual(len(r["detail"]["rulesets"]), 1); self.assertEqual(f.calls, [("GET", "repos/%s/rulesets/77" % CODE, None)])
    def test_dry_mode_no_calls(self):
        f = Fake(); r = C.execute(rq({}), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
if __name__ == "__main__": unittest.main()
