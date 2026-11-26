"""tests for the Dum-E ruleset ops (22-11): fake gh transport only, no GitHub, no NATS."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE, PLAN = Q.REPOS["code"], Q.REPOS["plan"]
CH = [dict(context="lint", integration_id=15368), dict(context="unit", integration_id=15368), dict(context="macos-shard-1", integration_id=15368), dict(context="macos-shard-2", integration_id=15368)]
def ruleset(checks=CH, rid=77):
    return dict(id=rid, name="main", target="branch", enforcement="active", conditions=dict(ref_name=dict(include=["~DEFAULT_BRANCH"], exclude=[])), bypass_actors=[], updated_at="t",
                rules=[dict(type="pull_request", parameters={}), dict(type="required_status_checks", parameters=dict(strict_required_status_checks_policy=True, do_not_enforce_on_create=False, required_status_checks=checks))])
class Fake:
    def __init__(self, rs=None): self.calls = []; self.rs = rs if rs is not None else ruleset(); self.put_override = None
    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "PUT":
            if self.put_override is not None: return 200, self.put_override
            self.rs = dict(self.rs, rules=body["rules"]); return 200, self.rs
        if path.startswith("repos/%s/rulesets/" % CODE): return 200, self.rs
        if path.startswith("repos/%s/rulesets?" % CODE): return 200, [dict(id=self.rs["id"], name="main")]
        if "/rules/branches/" in path: return 200, [dict(type="required_status_checks", ruleset_id=77, parameters=self.rs["rules"][1]["parameters"])]
        if "/protection" in path: raise C.Fatal(404, "HTTP 404 Branch not protected")
        return 200, {}
    def writes(self): return [c for c in self.calls if c[0] != "GET"]
def rq(op, payload=None, who="jarvis", reason="PR relaxation: macOS shards run nightly", repo=CODE, key=None):
    return Q.validate(Q.request(op, repo, "", payload or {}, who, reason, key))
class T(unittest.TestCase):
    def setUp(self): self.d = tempfile.mkdtemp(); C.PREV = self.d + "/prev.json"
    def test_ops_listed(self): self.assertIn("ruleset.get", Q.OPS); self.assertIn("ruleset.update_required_checks", Q.OPS)
    def test_allow_list_update_jarvis_wanda_only(self):
        for who in ("jarvis", "wanda"): rq("ruleset.update_required_checks", dict(remove=["x"]), who)
        for who in ("cap", "banner", "romanoff", "tower", "friday"):
            with self.assertRaises(Q.Invalid): rq("ruleset.update_required_checks", dict(remove=["x"]), who)
    def test_get_open_to_team(self): rq("ruleset.get", {}, "cap"); rq("ruleset.get", dict(branches=["main", "nightly"]), "tower")
    def test_get_bad_branch(self):
        with self.assertRaises(Q.Invalid): rq("ruleset.get", dict(branches=["a..b"]))
    def test_reason_required(self):
        for r in ("", "   ", "short"):
            with self.assertRaises(Q.Invalid): rq("ruleset.update_required_checks", dict(remove=["x"]), reason=r)
    def test_repo_must_be_code(self):
        with self.assertRaises(Q.Invalid): rq("ruleset.update_required_checks", dict(remove=["x"]), repo=PLAN)
    def test_payload_forms(self):
        U = "ruleset.update_required_checks"
        for bad in ({}, dict(set=["a"], add=["b"]), dict(restore_key="k", add=["b"]), dict(add=["a"], remove=["a"]), dict(add=[]), dict(add=["a", "a"]), dict(add=[" a"]), dict(remove=["a"], bogus=1), dict(remove=["a"], dry_run="yes"), dict(remove=["a"], ruleset_id=0), dict(remove="a")):
            with self.assertRaises(Q.Invalid, msg=str(bad)): rq(U, bad)
        rq(U, dict(add=["a"], remove=["b"], dry_run=True, ruleset_id=5)); rq(U, dict(set=["a"])); rq(U, dict(restore_key="abc-1"))
    def test_not_a_batch_step(self):
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("batch", CODE, "", dict(steps=[dict(op="ruleset.get")]), "jarvis"))
    def test_request_id_key(self):
        self.assertEqual(rq("ruleset.get", {}, key="my-op-1")["key"], "my-op-1")
    def test_get_summary_and_branches(self):
        f = Fake(); r = C.execute(rq("ruleset.get", dict(branches=["main", "nightly"])), False, f); d = r["detail"]
        self.assertEqual(r["status"], "done"); self.assertEqual(d["rulesets"][0]["required_checks"], ["lint", "unit", "macos-shard-1", "macos-shard-2"]); self.assertEqual(d["rulesets"][0]["refs"]["include"], ["~DEFAULT_BRANCH"])
        self.assertEqual(sorted(d["branches"]), ["main", "nightly"]); self.assertEqual(d["branches"]["main"]["effective_required_checks"][0]["ruleset_id"], 77); self.assertIn("none", d["branches"]["main"]["classic_protection"]); self.assertEqual(f.writes(), [])
    def test_get_dry_mode_no_calls(self):
        f = Fake(); r = C.execute(rq("ruleset.get"), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run")
    def test_update_dry_run_payload_reads_only(self):
        f = Fake(); r = C.execute(rq("ruleset.update_required_checks", dict(remove=["macos-shard-1", "macos-shard-2"], dry_run=True)), False, f)
        self.assertEqual(r["status"], "dry_run"); self.assertEqual(f.writes(), []); self.assertEqual(r["detail"]["removed"], ["macos-shard-1", "macos-shard-2"]); self.assertEqual(r["detail"]["new"], ["lint", "unit"]); self.assertTrue(r["detail"]["would_change"]); self.assertFalse(os.path.exists(C.PREV))
    def test_update_global_dry_mode_zero_calls(self):
        f = Fake(); r = C.execute(rq("ruleset.update_required_checks", dict(remove=["unit"])), True, f); self.assertEqual(f.calls, []); self.assertEqual(r["status"], "dry_run"); self.assertIn("PUT", r["detail"]["would"][0])
    def test_update_applies_only_rules_and_keeps_other_params(self):
        f = Fake(); req = rq("ruleset.update_required_checks", dict(remove=["macos-shard-1", "macos-shard-2"]), key="k1"); r = C.execute(req, False, f)
        self.assertEqual(r["status"], "done"); w = f.writes(); self.assertEqual(len(w), 1); self.assertEqual(w[0][0], "PUT"); self.assertEqual(w[0][1], "repos/%s/rulesets/77" % CODE); self.assertEqual(list(w[0][2]), ["rules"])
        rule = [x for x in w[0][2]["rules"] if x["type"] == "required_status_checks"][0]["parameters"]; self.assertEqual([x["context"] for x in rule["required_status_checks"]], ["lint", "unit"]); self.assertTrue(rule["strict_required_status_checks_policy"]); self.assertEqual(rule["required_status_checks"][0]["integration_id"], 15368)
        self.assertIn("pull_request", [x["type"] for x in w[0][2]["rules"]]); self.assertEqual(r["detail"]["audit"]["removed"], ["macos-shard-1", "macos-shard-2"]); self.assertEqual(C.ruleset_audit(r)["ruleset_id"], 77)
        self.assertEqual(C.prev_load()["k1"]["names"], ["lint", "unit", "macos-shard-1", "macos-shard-2"]); self.assertEqual(r["detail"]["_undo"]["payload"], dict(restore_key="k1"))
    def test_noop_when_already_true_and_absent_reported(self):
        f = Fake(); r = C.execute(rq("ruleset.update_required_checks", dict(remove=["nothere"])), False, f); self.assertEqual(r["status"], "noop"); self.assertEqual(f.writes(), []); self.assertEqual(r["detail"]["remove_not_present"], ["nothere"])
    def test_add_and_set(self):
        f = Fake(); r = C.execute(rq("ruleset.update_required_checks", dict(add=["lint", "new-check"])), False, f); self.assertEqual(r["detail"]["added"], ["new-check"])
        f2 = Fake(); r = C.execute(rq("ruleset.update_required_checks", dict(set=["unit", "lint"])), False, f2); self.assertEqual(r["detail"]["new"], ["unit", "lint"]); self.assertEqual(f2.writes()[0][2]["rules"][1]["parameters"]["required_status_checks"][0]["integration_id"], 15368)
    def test_refuses_empty_result(self):
        f = Fake(); r = C.execute(rq("ruleset.update_required_checks", dict(remove=["lint", "unit", "macos-shard-1", "macos-shard-2"])), False, f); self.assertEqual(r["status"], "failed"); self.assertEqual(f.writes(), [])
    def test_restore_from_stored_previous(self):
        f = Fake(); C.execute(rq("ruleset.update_required_checks", dict(remove=["macos-shard-1"]), key="k2"), False, f); self.assertEqual(C.rs_names(C.rs_rule(f.rs)), ["lint", "unit", "macos-shard-2"])
        r = C.execute(rq("ruleset.update_required_checks", dict(restore_key="k2"), key="k3"), False, f); self.assertEqual(r["status"], "done"); self.assertEqual(C.rs_names(C.rs_rule(f.rs)), ["lint", "unit", "macos-shard-1", "macos-shard-2"])
        r = C.execute(rq("ruleset.update_required_checks", dict(restore_key="nokey"), key="k4"), False, f); self.assertEqual(r["status"], "failed")
    def test_redelivery_keeps_original_previous(self):
        f = Fake(); req = rq("ruleset.update_required_checks", dict(remove=["unit"]), key="k5"); C.execute(req, False, f); C.execute(req, False, f, redelivered=True); self.assertEqual(C.prev_load()["k5"]["names"], ["lint", "unit", "macos-shard-1", "macos-shard-2"])
    def test_verify_answer_mismatch_fails(self):
        f = Fake(); f.put_override = ruleset(CH); r = C.execute(rq("ruleset.update_required_checks", dict(remove=["unit"])), False, f); self.assertEqual(r["status"], "failed"); self.assertIn("expected", r["detail"]["error"])
    def test_two_candidate_rulesets_ask_for_id(self):
        f = Fake(); f2 = f.__call__
        def multi(m, path, body=None):
            if m == "GET" and path.startswith("repos/%s/rulesets?" % CODE): return 200, [dict(id=77), dict(id=78)]
            if m == "GET" and path.endswith("/78"): return 200, ruleset(rid=78)
            return f2(m, path, body)
        r = C.execute(rq("ruleset.update_required_checks", dict(remove=["unit"])), False, multi); self.assertEqual(r["status"], "failed"); self.assertIn("ruleset_id", r["detail"]["error"])
    def test_no_ledger_step(self): self.assertIsNone(C.ledger_row(rq("ruleset.update_required_checks", dict(remove=["x"]))))
if __name__ == "__main__": unittest.main()
