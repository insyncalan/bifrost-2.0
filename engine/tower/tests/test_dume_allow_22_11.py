"""tests for the Dum-E requester allow lists (22-11): reads state/dume-allow.json, no GitHub, no NATS, no writes."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q
LIVE = os.path.join(os.path.expanduser("~"), "wo", "state", "dume-allow.json")
CODE, PLAN = Q.REPOS["code"], Q.REPOS["plan"]
SEEN = {   # real requesters seen live in state/dume-audit.jsonl on 22-11 (test ids excluded)
    "pr.create": ["creaite-cap", "cap", "banner"], "issue.create": ["jarvis", "wo-sub-in"],
    "issue.comment": ["jarvis", "wo-sub-in", "cap", "banner", "stark", "wanda"], "issue.close": ["jarvis"],
    "issue.reopen": ["wanda"], "issue.label.add": ["jarvis", "wanda"], "issue.label.remove": ["jarvis", "wanda"],
    "issue.body.edit": ["Romanoff", "romanoff", "board_poller", "cap", "creaite-cap", "stark"],
    "project.item.add": ["jarvis"], "project.field.set": ["jarvis"], "batch": ["jarvis", "wanda"], "git.ref.create": [],
    "pr.merge": [], "pr.close": [], "run.rerun": [], "run.cancel": [],
    "git.fetch": ["gates_push", "wanda"], "pr.diff": ["done_check", "wanda"]}
SCRIPTS = {"batch": ["board_cleanup", "daily_cut", "ledger_sync", "ledger.publish"], "git.ref.create": ["daily_cut"],
           "project.field.set": ["ledger_sync", "ledger.publish"], "project.item.add": ["ledger_sync", "ledger.publish"]}
def rq(op, who, payload=None, repo=CODE, target="1"):
    return Q.validate(Q.request(op, repo, target, payload or {}, who, "t", None))
class T(unittest.TestCase):
    def setUp(self): self.live = json.load(open(LIVE))
    def test_every_write_op_has_a_list(self):
        for op in ("pr.merge", "pr.close", "pr.create", "run.rerun", "run.cancel", "issue.create", "issue.comment", "issue.label.add", "issue.label.remove", "issue.close", "issue.reopen", "issue.body.edit", "project.item.add", "project.field.set", "git.ref.create", "batch"):
            self.assertIsInstance(self.live.get(op), list, op); self.assertIn("jarvis", self.live[op]); self.assertIn("wanda", self.live[op])
    def test_earlier_entries_kept(self):
        self.assertIn("gates_push", self.live["git.fetch"]); self.assertIn("done_check", self.live["pr.diff"]); self.assertIn("keeper", self.live["pr.diff"])
    def test_seen_requesters_allowed(self):
        for op, who in SEEN.items():
            for w in who + SCRIPTS.get(op, []): self.assertTrue(Q.allowed(op, w), (op, w))
    def test_case_insensitive(self): self.assertTrue(Q.allowed("issue.body.edit", "ROMANOFF"))
    def test_strangers_refused_on_dangerous_ops(self):
        for op in ("pr.merge", "pr.close", "run.rerun", "run.cancel", "git.ref.create", "batch", "issue.close"):
            for w in ("cap", "banner", "stark", "romanoff", "friday", "tower", "stranger", "wanda-test"):
                if (op, w) != ("pr.merge", "cap"): self.assertFalse(Q.allowed(op, w), (op, w))   # 26-11: cap may merge (Alan ~13:49), see test_26_11_cap_may_merge_and_nobody_else_new
    def test_project_field_set_friday_granted_strangers_refused(self):   # Alan 23-11: Friday is granted project.field.set (board hygiene); everyone else still refused
        self.assertTrue(Q.allowed("project.field.set", "friday"))
        for w in ("cap", "banner", "stark", "romanoff", "tower", "stranger", "wanda-test"): self.assertFalse(Q.allowed("project.field.set", w), w)
    def test_merge_rerun_cancel_jarvis_wanda_only(self):
        rq("pr.merge", "jarvis", dict(sha="a" * 40)); rq("pr.merge", "wanda", dict(sha="a" * 40)); rq("run.rerun", "wanda"); rq("run.cancel", "jarvis")
        for op, pl in (("pr.merge", dict(sha="a" * 40)), ("run.rerun", {}), ("run.cancel", {}), ("pr.close", {})):
            with self.assertRaises(Q.Invalid): rq(op, "banner" if op == "pr.merge" else "cap", pl)   # 26-11: cap may merge (Alan ~13:49)
    def test_leads_can_create_prs_and_comment(self):
        for w in ("cap", "banner", "stark", "creaite-cap"): rq("pr.create", w, dict(head="b", base="main", title="t"), CODE, ""); rq("issue.comment", w, dict(body="x"), PLAN, "5")
    def test_leads_cannot_write_labels_or_close(self):
        for op, pl in (("issue.label.add", dict(labels=["a"])), ("issue.close", {})):
            with self.assertRaises(Q.Invalid): rq(op, "stark", pl, PLAN, "5")
    def test_list_replaces_whole_entry(self):
        p = tempfile.mkdtemp() + "/a.json"; json.dump({"pr.merge": ["x"]}, open(p, "w"))
        self.assertTrue(Q.allowed("pr.merge", "x", p)); self.assertFalse(Q.allowed("pr.merge", "jarvis", p))
    def test_missing_or_bad_file_means_defaults(self):
        p = tempfile.mkdtemp() + "/bad.json"; open(p, "w").write("{nope")
        for path in (p, p + ".missing"):   # 26-11 fail closed: code defaults still apply, ops without a default are refused naming the file
            self.assertTrue(Q.allowed("git.fetch", "cap", path)); self.assertFalse(Q.allowed("ruleset.update_required_checks", "cap", path))
            for op in ("pr.merge", "issue.create", "issue.comment"): self.assertFalse(Q.allowed(op, "anyone", path), op); self.assertIn(path, Q.allow_reason(op, "anyone", path))
            self.assertTrue(Q.allowed("issue.get", "anyone", path))
    def test_26_11_missing_op_entry_refused_and_not_object(self):
        d = tempfile.mkdtemp(); p = d + "/a.json"; json.dump({"pr.merge": ["x"]}, open(p, "w"))
        self.assertFalse(Q.allowed("issue.comment", "anyone", p)); self.assertIn("no entry", Q.allow_reason("issue.comment", "anyone", p)); self.assertTrue(Q.allowed("pr.merge", "x", p))
        q = d + "/l.json"; json.dump(["x"], open(q, "w")); self.assertFalse(Q.allowed("issue.create", "jarvis", q)); self.assertIn(q, Q.allow_reason("issue.create", "jarvis", q))
    def test_26_11_live_file_every_write_op_has_entry(self):
        for op in Q.OPS:
            if op not in Q.OPEN_READS and op != "ledger.remove": self.assertTrue(op in self.live or op in Q.ALLOW_DEFAULT, op)
    def test_ruleset_update_default_jarvis_wanda(self):
        self.assertTrue(Q.allowed("ruleset.update_required_checks", "jarvis")); self.assertTrue(Q.allowed("ruleset.update_required_checks", "wanda")); self.assertFalse(Q.allowed("ruleset.update_required_checks", "cap"))
    def test_reads_stay_open(self):
        for op in ("issue.get", "issue.get.many", "run.list", "run.jobs", "pr.list", "pr.reviews.get"): self.assertTrue(Q.allowed(op, "anyone"), op)
    def test_d3_readers_allowed_22_11(self):
        for w in ("done_check", "bifrost_ready", "bifrost_live"): self.assertTrue(Q.allowed("git.fetch", w), w)
        for w in ("bifrost_ready", "bifrost_live", "done_check"): self.assertTrue(Q.allowed("pr.diff", w), w)
        for w in ("bifrost_ready", "bifrost_live", "wanda", "jarvis", "cap"): self.assertTrue(Q.allowed("ruleset.get", w), w)
        self.assertFalse(Q.allowed("ruleset.get", "stranger")); self.assertFalse(Q.allowed("git.fetch", "stranger"))
        self.assertFalse(Q.allowed("ruleset.update_required_checks", "bifrost_ready"))   # readers never get the ruleset write
    def test_shield_repo_is_read_only_22_11(self):
        SH = Q.READ_ONLY_REPOS["shield"]
        rq("git.fetch", "bifrost_ready", dict(ref="main"), SH, ""); rq("pr.diff", "wanda", {}, SH, "5")
        for op, pl, tg in (("pr.merge", dict(sha="a" * 40), "5"), ("issue.comment", dict(body="x"), "5"), ("git.ref.create", dict(ref="r", sha="a" * 40), ""), ("batch", dict(steps=[dict(op="issue.close")]), ""), ("ruleset.get", {}, "")):
            with self.assertRaises(Q.Invalid): rq(op, "jarvis", pl, SH, tg)
    # 26-11 (Alan ~13:49: "where Cap writes a fix, Cap WILL also give the read on it.. and close it to Merged State"): requester cap, and only cap, is added to pr.merge, and to nothing else
    def test_26_11_cap_may_merge_and_nobody_else_new(self):
        self.assertEqual(self.live["pr.merge"], ["jarvis", "wanda", "merge_train", "mj2", "cap"])
        self.assertTrue(Q.allowed("pr.merge", "cap")); rq("pr.merge", "cap", dict(sha="a" * 40))
        for w in ("creaite-cap", "banner", "stark", "parker", "romanoff", "friday", "made-up", "cap2", "capx"):
            self.assertFalse(Q.allowed("pr.merge", w), w)
            with self.assertRaises(Q.Invalid): rq("pr.merge", w, dict(sha="a" * 40))
        for op in ("pr.close", "run.rerun", "run.cancel", "git.ref.create", "batch", "issue.close", "pr.ready", "pr.retarget", "branch.push"): self.assertFalse(Q.allowed(op, "cap"), op)
        with self.assertRaises(Q.Invalid): rq("pr.merge", "cap", dict(sha="abc"))   # the full expected head sha is still required
if __name__ == "__main__": unittest.main()
