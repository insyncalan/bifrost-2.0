"""24-11: run.log escape flag, run.jobs ids, workflow.run. Stubs only: fake gh transport, no GitHub, no NATS."""
import json, os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
def wf(target="tests.yml", payload=None, by="jarvis"): return Q.request("workflow.run", CODE, target, payload if payload is not None else dict(ref="feature/x", inputs=dict(files="a.py", macos="true")), by)
class Gh:
    def __init__(s, runs=None): s.calls = []; s.runs = runs if runs is not None else {"workflow_runs": [dict(id=77, status="queued", created_at="2026-11-24T11:30:00Z", html_url="u", head_sha="a" * 40)]}
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        if method == "POST": return 204, None
        return 200, s.runs
class EscapeFlag(unittest.TestCase):
    def raw(self, path):
        t = dict(status=200, headers={}, body_text="log text", stderr="")
        with mock.patch.object(C.gh_shared, "gh_raw", return_value=t) as m: out = C.gh_call("GET", path)
        return m.call_args[0][0], out
    def test_logs_path_gets_flag_and_returns_text(self):
        args, out = self.raw("repos/o/r/actions/jobs/5/logs"); self.assertIn("--allow-escape-sequences", args); self.assertEqual(out, (200, "log text"))
    def test_other_paths_do_not(self):
        args, _ = self.raw("repos/o/r/actions/runs/5/jobs"); self.assertNotIn("--allow-escape-sequences", args)
class RunJobs(unittest.TestCase):
    def test_ids_urls_steps(self):
        jobs = {"jobs": [dict(id=9, name="Linux", conclusion="failure", status="completed", started_at="s", completed_at="e", html_url="https://x/9", steps=[dict(name="Run tests", conclusion="failure", number=3)])]}
        r = C.execute(Q.validate(Q.request("run.jobs", CODE, "123", {}, "wanda")), False, lambda m, p, b=None: (200, jobs))
        j = r["detail"]["jobs"][0]; self.assertEqual((j["id"], j["html_url"], j["name"], j["conclusion"]), (9, "https://x/9", "Linux", "failure")); self.assertEqual(j["steps"], [dict(name="Run tests", conclusion="failure")])
class WorkflowRun(unittest.TestCase):
    def test_dispatch_and_latest_run(self):
        gh = Gh(); r = C.execute(Q.validate(wf()), False, gh); self.assertEqual(r["status"], "done")
        self.assertEqual(gh.calls[0], ("POST", "repos/%s/actions/workflows/tests.yml/dispatches" % CODE, {"ref": "feature/x", "inputs": {"files": "a.py", "macos": "true"}}))
        self.assertEqual(gh.calls[1][0], "GET"); self.assertIn("event=workflow_dispatch&branch=feature/x&per_page=1".replace("/", "%2F"), gh.calls[1][1])
        d = r["detail"]; self.assertEqual(d["http"], 204); self.assertEqual(d["latest_run"]["id"], 77)
    def test_no_inputs_and_no_run_found(self):
        gh = Gh({"workflow_runs": []}); r = C.execute(Q.validate(wf(payload=dict(ref="main"))), False, gh)
        self.assertEqual(gh.calls[0][2], {"ref": "main"}); self.assertNotIn("latest_run", r["detail"]); self.assertEqual(r["status"], "done")
    def test_dry_run_writes_nothing(self):
        gh = Gh(); r = C.execute(Q.validate(wf()), True, gh); self.assertEqual(gh.calls, []); self.assertEqual(r["status"], "dry_run")
    def test_allow_list(self):
        for who in ("jarvis", "wanda"): Q.validate(wf(by=who))
        for who in ("romanoff", "cap", "friday", "banner"):
            with self.assertRaises(Q.Invalid) as cm: Q.validate(wf(by=who))
            self.assertIn("not on the allow list for workflow.run", str(cm.exception))
    def test_bad_workflow_names(self):
        for t in ("../x.yml", ".github/workflows/tests.yml", "tests.txt", "tests", "", "a b.yml", "..yml", "7"):
            with self.assertRaises(Q.Invalid, msg=t): Q.validate(wf(target=t))
        Q.validate(wf(target="tests.yaml"))
    def test_bad_refs(self):
        for ref in ("", "../x", "refs/heads/x", "-x", "a b", "a;b", "x.lock", "a//b", 5, None):
            with self.assertRaises(Q.Invalid, msg=str(ref)): Q.validate(wf(payload=dict(ref=ref)))
        for ref in ("main", "feature/row-1262", "v1.3.5"): Q.validate(wf(payload=dict(ref=ref)))
    def test_bad_inputs_and_keys(self):
        for ins in ({"a": True}, {"a": 1}, {"a b": "x"}, "x", [], {"a": "x" * 2001}, {"a": "x\x00y"}):
            with self.assertRaises(Q.Invalid, msg=str(ins)): Q.validate(wf(payload=dict(ref="main", inputs=ins)))
        with self.assertRaises(Q.Invalid): Q.validate(wf(payload=dict(ref="main", extra="x")))
    def test_not_in_batch_and_not_on_read_only_repo(self):
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("batch", CODE, "", dict(steps=[dict(op="workflow.run", target="tests.yml", payload=dict(ref="main"))]), "jarvis"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("workflow.run", Q.READ_ONLY_REPOS["shield"], "tests.yml", dict(ref="main"), "jarvis"))
    def test_no_ledger_step(self):
        self.assertIsNone(C.ledger_row(wf()) if hasattr(C, "ledger_row") else None)
if __name__ == "__main__": unittest.main()
