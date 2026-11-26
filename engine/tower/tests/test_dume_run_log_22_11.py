"""run.log Dum-E op (23-11): failed step log tails + failing test names. Stubs only: fake gh transport, no GitHub, no NATS."""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C
CODE = Q.REPOS["code"]
def rq(target="44893690921", payload=None, by="wanda"): return Q.validate(Q.request("run.log", CODE, target, payload if payload is not None else {}, by))
JOBS = {"jobs": [dict(id=1, name="macOS shard 1", conclusion="failure", steps=[dict(name="Run tests", conclusion="failure")]),
                 dict(id=2, name="Linux shard 1", conclusion="success", steps=[]),
                 dict(id=3, name="macOS shard 2", conclusion="failure", steps=[dict(name="Run tests", conclusion="failure")])]}
def log(n=200, extra=()):
    L = ["2026-11-22T10:00:00.1Z ##[group]Set up job", "2026-11-22T10:00:00.2Z ok"]
    L += ["2026-11-22T10:00:01.0Z ##[group]Run pytest"] + ["2026-11-22T10:00:02.0Z line %d" % i for i in range(n)]
    L += list(extra) + ["2026-11-22T10:00:03.0Z ##[error]Process completed with exit code 1.", "2026-11-22T10:00:04.0Z ##[group]Post Run x", "2026-11-22T10:00:05.0Z cleanup"]
    return "\n".join(L)
class Gh:
    def __init__(s, logs=None): s.calls = []; s.logs = logs or {}
    def __call__(s, method, path, body=None):
        s.calls.append((method, path))
        if path.endswith("/logs"): return 200, s.logs.get(int(path.split("/")[-2]), log())
        return 200, JOBS
class T(unittest.TestCase):
    def test_failed_only_tail_and_names(self):
        gh = Gh({1: log(extra=["FAILED tests/test_a.py::test_x - AssertionError: no", "ERROR tests/test_b.py::test_y"]), 3: log(extra=["FAILED tests/test_c.py::test_z"])})
        r = C.execute(rq(payload={"failed_only": True}), False, gh); d = r["detail"]; self.assertEqual(r["status"], "done")
        self.assertEqual(d["jobs_total"], 3); self.assertEqual([j["id"] for j in d["jobs"]], [1, 3])
        st = d["jobs"][0]["steps"]; self.assertEqual(len(st), 1); self.assertEqual(st[0]["step"], "Run pytest"); self.assertEqual(len(st[0]["lines"]), 80)
        self.assertIn("##[error]Process completed with exit code 1.", st[0]["lines"]); self.assertFalse(st[0]["lines"][0].startswith("2026"))
        self.assertIn("FAILED tests/test_a.py::test_x - AssertionError: no", d["failing"]); self.assertIn("FAILED tests/test_c.py::test_z", d["failing"]); self.assertIn("ERROR tests/test_b.py::test_y", d["failing"])
        self.assertEqual(len(gh.calls), 3); self.assertTrue(all(m == "GET" for m, _ in gh.calls)); self.assertEqual(d["jobs"][0]["failed_steps"], ["Run tests"])
    def test_job_filter_by_name_and_id(self):
        r = C.execute(rq(payload={"job": "shard 2"}), False, Gh()); self.assertEqual([j["id"] for j in r["detail"]["jobs"]], [3])
        r = C.execute(rq(payload={"job": 2}), False, Gh()); self.assertEqual([j["id"] for j in r["detail"]["jobs"]], [2])
        r = C.execute(rq(payload={"job": "linux", "failed_only": True}), False, Gh()); self.assertEqual(r["detail"]["jobs"], [])
    def test_no_failed_only_shows_all_jobs(self):
        r = C.execute(rq(), False, Gh()); self.assertEqual(len(r["detail"]["jobs"]), 3)
    def test_secrets_masked(self):
        sec = "ghp_" + "A" * 30
        gh = Gh({1: log(extra=["FAILED x token=abcdefgh123456 " + sec, "Authorization: Bearer abcdefghijkl", "password: hunter2hunter2"])})
        r = C.execute(rq(payload={"job": 1}), False, gh); t = json.dumps(r)
        for bad in (sec, "abcdefgh123456", "abcdefghijkl", "hunter2hunter2"): self.assertNotIn(bad, t)
        self.assertIn("***", t)
    def test_cap_20kb(self):
        big = log(n=3000, extra=["FAILED t%d - AssertionError %s" % (i, "y" * 100) for i in range(300)])
        r = C.execute(rq(payload={"failed_only": True}), False, Gh({1: big, 3: big})); d = r["detail"]
        self.assertLessEqual(len(json.dumps(d["jobs"])), 20000); self.assertTrue(d["truncated"]); self.assertTrue(d["failing"])
    def test_log_error_is_row_error(self):
        def call(m, p, b=None):
            if p.endswith("/logs"): raise C.Fatal(410, "HTTP 410 gone")
            return 200, JOBS
        r = C.execute(rq(payload={"job": 1}), False, call); self.assertEqual(r["status"], "done"); self.assertIn("410", r["detail"]["jobs"][0]["error"])
    def test_no_step_error_uses_log_end(self):
        t, fl = C.log_view("a\nb\nc", 2); self.assertEqual(t[0]["lines"], ["b", "c"]); self.assertEqual(fl, [])
    def test_transport_returns_text_for_logs(self):
        orig = C.gh_shared.gh_raw
        try:
            C.gh_shared.gh_raw = lambda args, input_text=None, timeout=120: dict(status=200, headers={}, body_text="plain log\nline", stderr="")
            self.assertEqual(C.gh_call("GET", "repos/o/r/actions/jobs/9/logs"), (200, "plain log\nline"))
            C.gh_shared.gh_raw = lambda args, input_text=None, timeout=120: dict(status=200, headers={}, body_text='{"a": 1}', stderr="")
            self.assertEqual(C.gh_call("GET", "repos/o/r/actions/runs/9/jobs"), (200, {"a": 1}))
        finally: C.gh_shared.gh_raw = orig
    def test_transport_follows_log_redirect_and_reports_empty(self):
        import urllib.request
        orig, ou = C.gh_shared.gh_raw, urllib.request.urlopen
        class R:
            def __enter__(s): return s
            def __exit__(s, *a): pass
            def read(s, n): return b"redirected log"
        try:
            C.gh_shared.gh_raw = lambda args, input_text=None, timeout=120: dict(status=302, headers={"location": "https://blob.example/x?sig=1"}, body_text="", stderr="")
            urllib.request.urlopen = lambda req, timeout=0: R()
            self.assertEqual(C.gh_call("GET", "repos/o/r/actions/jobs/9/logs"), (200, "redirected log"))
        finally: C.gh_shared.gh_raw = orig; urllib.request.urlopen = ou
        r = C.execute(rq(payload={"job": 1}), False, lambda m, p, b=None: (200, "") if p.endswith("/logs") else (200, JOBS)); self.assertIn("no log text", r["detail"]["jobs"][0]["error"])
    def test_allow_and_validation(self):
        for who in ("wanda", "jarvis", "romanoff", "wo-sub-in", "parker"): rq(by=who)   # 26-11 Wanda (permission owner): parker may read run logs, so no direct gh reads
        for who in ("cap", "stranger"):
            with self.assertRaises(Q.Invalid): rq(by=who)
        with open(os.path.join(os.path.expanduser("~"), "wo", "state", "dume-allow.json")) as f: self.assertEqual(json.load(f)["run.log"], ["wanda", "jarvis", "romanoff", "wo-sub-in", "parker"])
        for bad in ({"failed_only": False}, {"x": 1}, {"job": ""}, {"job": "a" * 101}):
            with self.assertRaises(Q.Invalid): rq(payload=bad)
        with self.assertRaises(Q.Invalid): rq(target="abc")
        self.assertIn("run.log", Q.OPS); self.assertIsNone(C.ledger_row(rq()))
    def test_dry_run_no_call(self):
        gh = Gh(); r = C.execute(rq(), True, gh); self.assertEqual(r["status"], "dry_run"); self.assertEqual(gh.calls, [])
if __name__ == "__main__": unittest.main()
