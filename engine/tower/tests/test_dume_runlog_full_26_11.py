"""run.log --full (26-11): the whole masked job log is saved on the tower, the result holds counts only. Stubs only: fake gh transport, no GitHub, no NATS."""
import asyncio, contextlib, io, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C, dume_cli as CLI
CODE = Q.REPOS["code"]
RUN = "45711047993"
SECRET = "ghp_" + "Z" * 30
def rq(target=RUN, payload=None, by="wanda"): return Q.validate(Q.request("run.log", CODE, target, {"full": True} if payload is None else payload, by))
JOBS = {"jobs": [dict(id=11, name="macOS shard 1", conclusion="success", steps=[]),
                 dict(id=12, name="macOS shard 2", conclusion="failure", steps=[dict(name="Run tests", conclusion="failure")])]}
def log(ok=3, fail=0, extra=()):
    L = ["﻿2026-11-26T10:00:00.1000000Z ##[group]Run tests"]
    L += ["2026-11-26T10:00:01.0000000Z OK    test_ok_%d.py  (1.4s)" % i for i in range(ok)]
    L += ["2026-11-26T10:00:02.0000000Z FAIL  test_bad_%d.py  (2.0s)" % i for i in range(fail)]
    L += ["2026-11-26T10:00:03.0000000Z " + x for x in extra]
    L += ["2026-11-26T10:00:04.0000000Z OKAY not counted", "2026-11-26T10:00:05.0000000Z   OK indented not counted", "2026-11-26T10:00:06.0000000Z FAILED not counted"]
    return "\n".join(L) + "\n"
class Gh:
    def __init__(s, logs=None, jobs=None): s.calls = []; s.logs = logs or {}; s.jobs = jobs or JOBS
    def __call__(s, method, path, body=None):
        s.calls.append((method, path))
        if path.endswith("/logs"):
            v = s.logs.get(int(path.split("/")[-2]), log())
            if isinstance(v, Exception): raise v
            return 200, v
        return 200, s.jobs
class T(unittest.TestCase):
    def setUp(s):
        s.tmp = tempfile.mkdtemp(prefix="runlogs-test-"); s.had = hasattr(C, "RUNLOGS"); s.old = getattr(C, "RUNLOGS", None); C.RUNLOGS = os.path.join(s.tmp, "runlogs")
    def tearDown(s):
        if s.had: C.RUNLOGS = s.old
        else: del C.RUNLOGS
        shutil.rmtree(s.tmp, ignore_errors=True)
    def files(s): return sorted(os.path.relpath(os.path.join(d, f), s.tmp) for d, _, fs in os.walk(s.tmp) for f in fs)
    def test_default_dir_is_under_state(s):
        s.assertTrue(s.had); s.assertEqual(s.old, C.ST + "/runlogs")
    def test_saves_whole_log_and_counts(s):
        gh = Gh({11: log(ok=500), 12: log(ok=2, fail=3)}); r = C.execute(rq(), False, gh); d = r["detail"]
        s.assertEqual(r["status"], "done"); s.assertEqual((d["run"], d["jobs_total"], d["jobs_shown"], d["full"]), (int(RUN), 2, 2, True))
        s.assertTrue(all(m == "GET" for m, _ in gh.calls)); s.assertEqual(len(gh.calls), 3)
        a, b = d["jobs"]
        s.assertEqual(set(a), {"id", "name", "conclusion", "path", "bytes", "lines", "ok_lines", "fail_lines"})
        s.assertEqual((a["id"], a["name"], a["conclusion"]), (11, "macOS shard 1", "success"))
        s.assertEqual(a["path"], os.path.join(C.RUNLOGS, RUN, "job-11.log")); s.assertEqual((a["lines"], a["ok_lines"], a["fail_lines"]), (504, 500, 0))
        s.assertEqual((b["lines"], b["ok_lines"], b["fail_lines"]), (9, 2, 3)); s.assertEqual(a["bytes"], os.path.getsize(a["path"]))
        with open(a["path"], encoding="utf-8", newline="") as f: s.assertEqual(f.read(), log(ok=500))
    def test_no_log_text_in_result(s):
        r = C.execute(rq(), False, Gh({11: log(extra=["marker-line-xyz"])})); t = json.dumps(r)
        for bad in ("marker-line-xyz", "test_ok_0.py", "##[group]"): s.assertNotIn(bad, t)
    def test_secret_masked_in_saved_file(s):
        sec = [SECRET, "token=abcdefgh123456", "Authorization: Bearer qwertyuiopas", "password: hunter2hunter2"]
        r = C.execute(rq(payload={"full": True, "job": 11}), False, Gh({11: log(extra=["using " + sec[0]] + sec[1:])}))
        with open(r["detail"]["jobs"][0]["path"], encoding="utf-8") as f: saved = f.read()
        for bad in (SECRET, "abcdefgh123456", "qwertyuiopas", "hunter2hunter2"): s.assertNotIn(bad, saved); s.assertNotIn(bad, json.dumps(r))
        s.assertIn("using ***", saved); s.assertIn("OK    test_ok_0.py", saved)
    def test_overwrite_on_repeat(s):
        C.execute(rq(), False, Gh({11: log(ok=50)})); r = C.execute(rq(), False, Gh({11: log(ok=1)}))
        row = r["detail"]["jobs"][0]; s.assertEqual(row["ok_lines"], 1); s.assertEqual(row["bytes"], len(log(ok=1).encode()))
        with open(row["path"], encoding="utf-8", newline="") as f: s.assertEqual(f.read(), log(ok=1))
        s.assertEqual(s.files(), ["runlogs/%s/job-11.log" % RUN, "runlogs/%s/job-12.log" % RUN])
    def test_job_and_failed_only_filters(s):
        r = C.execute(rq(payload={"full": True, "failed_only": True}), False, Gh()); s.assertEqual([j["id"] for j in r["detail"]["jobs"]], [12]); s.assertTrue(r["detail"]["failed_only"])
        s.assertEqual(s.files(), ["runlogs/%s/job-12.log" % RUN])
        r = C.execute(rq(payload={"full": True, "job": "shard 1"}), False, Gh()); s.assertEqual([j["id"] for j in r["detail"]["jobs"]], [11])
    def test_log_error_and_empty_are_row_errors(s):
        r = C.execute(rq(), False, Gh({11: C.Fatal(410, "HTTP 410 gone"), 12: ""})); a, b = r["detail"]["jobs"]
        s.assertEqual(r["status"], "done"); s.assertIn("410", a["error"]); s.assertIn("no log text", b["error"])
        for row in (a, b): s.assertNotIn("path", row)
        s.assertEqual(s.files(), [])
    def test_save_error_is_row_error(s):
        with open(C.RUNLOGS, "w") as f: f.write("a file where the directory should be")
        r = C.execute(rq(), False, Gh()); s.assertEqual(r["status"], "done")
        for row in r["detail"]["jobs"]: s.assertIn("save failed", row["error"]); s.assertNotIn("path", row)
    def test_job_id_must_be_digits(s):
        gh = Gh(jobs={"jobs": [dict(id="../../evil", name="x", conclusion="success"), dict(id=None, name="y", conclusion="success")]})
        r = C.execute(rq(), False, gh); s.assertEqual(len(gh.calls), 1); s.assertEqual(s.files(), [])
        for row in r["detail"]["jobs"]: s.assertIn("not digits", row["error"])
    def test_validation_and_allow(s):
        for who in ("wanda", "jarvis", "romanoff", "wo-sub-in", "parker"): rq(by=who)
        for who in ("cap", "stranger"):
            with s.assertRaises(Q.Invalid): rq(by=who)
        rq(payload={"full": True, "job": "macos", "failed_only": True})
        for bad in ({"full": False}, {"full": "true"}, {"full": 1}, {"full": True, "path": "/tmp/x"}, {"full": True, "dir": "x"}):
            with s.assertRaises(Q.Invalid): rq(payload=bad)
        with s.assertRaises(Q.Invalid): rq(target="../1")
    def test_without_full_writes_nothing(s):
        r = C.execute(rq(payload={}), False, Gh()); d = r["detail"]
        s.assertEqual(set(d), {"run", "jobs_total", "jobs_shown", "failed_only", "truncated", "jobs", "failing"}); s.assertIn("steps", d["jobs"][0]); s.assertEqual(s.files(), [])
    def test_dry_run_no_call_no_file(s):
        gh = Gh(); r = C.execute(rq(), True, gh); s.assertEqual(r["status"], "dry_run"); s.assertEqual(gh.calls, []); s.assertEqual(s.files(), [])
    def cli(s, args):
        sent = []
        class N:
            async def close(n): pass
        async def connect(): return N(), None
        async def ensure(js): pass
        async def publish(js, req): sent.append(Q.validate(req)); return False
        old = (Q.connect, Q.ensure_stream, Q.publish); Q.connect, Q.ensure_stream, Q.publish = connect, ensure, publish
        try:
            with contextlib.redirect_stdout(io.StringIO()): rc = asyncio.run(CLI.go(list(args)))
        finally: Q.connect, Q.ensure_stream, Q.publish = old
        return rc, sent
    def test_cli_full_flag(s):
        rc, sent = s.cli(["run-log", RUN, "--full", "--by", "romanoff", "--wait", "0"]); s.assertEqual(rc, 3)
        s.assertEqual((sent[0]["op"], sent[0]["target"], sent[0]["repo"], sent[0]["payload"]), ("run.log", RUN, CODE, {"full": True}))
        rc, sent = s.cli(["run-log", "--full", RUN, "--job", "macos", "--by", "wanda", "--wait", "0"]); s.assertEqual((sent[0]["target"], sent[0]["payload"]), (RUN, {"job": "macos", "full": True}))
        rc, sent = s.cli(["run-log", RUN, "--by", "wanda", "--wait", "0"]); s.assertEqual(sent[0]["payload"], {})
        s.assertIn("--full", CLI.__doc__)
if __name__ == "__main__": unittest.main()
