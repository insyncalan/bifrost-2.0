"""Dum-E one door (22-11, Alan): D1 git.fetch + pr.diff, D2 ledger decision ops, D6 request model (ID, statuses, github_done_ledger_pending). Stubs only: fake gh transport, fake git, in-memory KV, fake JetStream.
No GitHub call, no NATS, no real ledger row, no real state file is touched (state/audit/log paths are redirected to a temp dir)."""
import asyncio, json, os, sys, tempfile, time, types, unittest
sys.path.insert(0, os.path.join(os.path.expanduser("~"), "wo"))
import dume_queue as Q, dume_consumer as C, ledger_cmds, ledger_guard
PLAN, CODE = Q.REPOS["plan"], Q.REPOS["code"]; SHA = "a" * 40; NOW = 1_800_000_000
def run(c): return asyncio.run(c)
class Wrong(Exception): pass
class E:
    def __init__(s, key, value, rev): s.key, s.value, s.revision = key, value, rev
class KV:
    """in-memory ledger bucket with revisions; fail_update makes every write fail (a broken ledger step), fail_get makes every read fail"""
    def __init__(s, rows=None, extra=None):
        s.seq = 0; s.h = {}; s.fail_update = False; s.fail_get = False; s.writes = 0
        for k, v in list((rows or {}).items()) + list((extra or {}).items()): s._add(str(k), json.dumps(v).encode())
    def _add(s, k, v): s.seq += 1; s.h.setdefault(k, []).append(E(k, v, s.seq)); return s.seq
    async def get(s, k):
        if s.fail_get: raise OSError("nats down")
        if k not in s.h: raise KeyError(k)
        return s.h[k][-1]
    async def update(s, k, v, last=None):
        if s.fail_update: raise Wrong("ledger write failed")
        if s.h[k][-1].revision != last: raise Wrong("wrong last sequence")
        s.writes += 1; return s._add(k, v)
    def row(s, k): return json.loads(s.h[str(k)][-1].value)
class NC:
    async def close(self): pass
def opener_for(kv, fail_open=False):
    async def op():
        if fail_open: raise OSError("cannot connect")
        return NC(), kv
    return op
def rec(row, stage, **kw):
    d = dict(row=row, stage=stage, release="1.3.4", title="T", owner="", pr=None, hold="", src="open issue", by="ledger", ts=NOW - 100, gh_state=dict(issue_state="open", labels=[])); d.update(kw); return d
class Fake:
    def __init__(s, script=None): s.calls, s.script = [], script or {}
    def __call__(s, method, path, body=None):
        s.calls.append((method, path, body))
        for (m, p), v in s.script.items():
            if m == method and path.startswith(p):
                if isinstance(v, Exception): raise v
                return v
        return 200, {}
    def writes(s): return [c for c in s.calls if c[0] != "GET"]
class StateGH:
    """a tiny stateful GitHub issue: labels, state, body"""
    def __init__(s, labels=(), state="open", body=""): s.labels, s.state, s.body, s.calls = set(labels), state, body, []
    def writes(s): return [c for c in s.calls if c[0] != "GET"]
    def __call__(s, m, p, b=None):
        s.calls.append((m, p, b))
        if m == "GET": return 200, dict(labels=[dict(name=x) for x in s.labels], state=s.state, body=s.body)
        if m == "POST" and p.endswith("/labels"): s.labels |= set(b["labels"]); return 200, {}
        if m == "DELETE": s.labels.discard(__import__("urllib.parse").parse.unquote(p.rsplit("/", 1)[1])); return 200, {}
        if m == "PATCH":
            if "state" in b: s.state = b["state"]
            if "body" in b: s.body = b["body"]
        return 200, {}
class FakeGit:
    def __init__(s, tip=SHA, fetch_err=None, before=""): s.calls, s.tip, s.fetch_err, s.before, s.fetched = [], tip, fetch_err, before, False
    def __call__(s, args):
        s.calls.append(list(args))
        if "fetch" in args:
            s.fetched = True
            if s.fetch_err: return 128, "", s.fetch_err
            return 0, "", ""
        if "rev-parse" in args: v = s.tip if s.fetched else s.before; return (0, v + "\n", "") if v else (1, "", "")
        return 0, "", ""
def rq(op, target="5", payload=None, repo=PLAN, by="wanda", **kw): return Q.validate(Q.request(op, repo, target, payload or {}, by, **kw))
class Res:
    def __init__(s, d): s.data = json.dumps(d).encode()
class JS:
    """fake JetStream: results by subject (history kept), published requests listed"""
    def __init__(s): s.last, s.hist, s.sent = {}, [], []
    async def get_last_msg(s, stream, subj):
        if subj not in s.last: raise KeyError(subj)
        return Res(s.last[subj])
    async def publish(s, subj, data, headers=None):
        d = json.loads(data)
        if subj.startswith(Q.SUBJ_R): s.last[subj] = d; s.hist.append((d["key"], d["status"]))
        else: s.sent.append(d)
        return types.SimpleNamespace(duplicate=False)
    def statuses(s, key): return [st for k, st in s.hist if k == key]
    def result(s, key): return s.last.get(Q.result_subject(key))
class Msg:
    def __init__(s, req, n=1): s.data = json.dumps(req).encode(); s.metadata = types.SimpleNamespace(num_delivered=n); s.acked = s.naked = s.termed = False; s.delay = None
    async def ack(s): s.acked = True
    async def nak(s, delay=None): s.naked = True; s.delay = delay
    async def term(s): s.termed = True
class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.o = (C.AUDIT, C.LOGF, C.STATE, C.MIRROR, Q.mode); C.AUDIT, C.LOGF, C.STATE, C.MIRROR = self.d + "/audit", self.d + "/log", self.d + "/state.json", self.d + "/mirror"
        Q.mode = lambda: "live"; self.log = self.d + "/fixes.log"; self.js = JS(); self.st = dict(attempts={}, hold_until=0, hold_why="")
    def tearDown(self): C.AUDIT, C.LOGF, C.STATE, C.MIRROR, Q.mode = self.o
    def handle(self, req, kv, gh=None, n=1, git=None):
        m = Msg(req, n); gh = gh or Fake(); run(C.handle(self.js, m, self.st, opener_for(kv), self.log, gh, git)); return m, gh
class D1(Base):
    def test_git_fetch_validation(self):
        for good in ("main", "feature/x-1", "refs/heads/feature/x", "pull/12/head"): Q.validate(Q.request("git.fetch", CODE, "", dict(ref=good), "jarvis"))
        for bad in ({}, dict(ref=""), dict(ref="../x"), dict(ref="a..b"), dict(ref="-x"), dict(ref="--upload-pack=x"), dict(ref="x.lock"), dict(ref="refs/heads/"), dict(ref="a//b"), dict(ref="pull/x/head"), dict(ref="main", sha="zz"), dict(ref="a b")):
            with self.assertRaises(Q.Invalid, msg=str(bad)): Q.validate(Q.request("git.fetch", CODE, "", bad, "jarvis"))
    def test_git_fetch_runs_read_only_fetch_into_mirror(self):
        g = FakeGit(); r = C.execute(rq("git.fetch", "", dict(ref="feature/x", sha=SHA), CODE), False, Fake(), git=g)
        self.assertEqual((r["status"], r["detail"]["sha"], r["detail"]["local_ref"]), ("done", SHA, "refs/mirror/heads/feature/x")); self.assertEqual(r["gh_calls"] > 0, True)
        flat = [" ".join(c) for c in g.calls]; self.assertTrue(any(" init --bare" in x or x.startswith("init --bare") for x in flat))
        fetch = [c for c in g.calls if "fetch" in c][0]; self.assertIn("+refs/heads/feature/x:refs/mirror/heads/feature/x", fetch); self.assertIn("https://github.com/%s.git" % CODE, fetch)
        for c in g.calls:
            for bad in ("push", "--prune", "--force", "-f", "--delete", "update-ref", "branch", "remote"): self.assertNotIn(bad, c)
        self.assertTrue(r["detail"]["mirror"].startswith(C.MIRROR) and r["detail"]["mirror"].endswith("insyncalan__clark.git"))
    def test_git_fetch_pull_ref_noop_conflict_failed_transient(self):
        g0 = FakeGit(); r = C.execute(rq("git.fetch", "", dict(ref="pull/9/head"), CODE), False, Fake(), git=g0); self.assertEqual(r["detail"]["local_ref"], "refs/mirror/pull/9"); self.assertIn("+refs/pull/9/head:refs/mirror/pull/9", [c for c in g0.calls if "fetch" in c][0])
        self.assertEqual(C.execute(rq("git.fetch", "", dict(ref="main"), CODE), False, Fake(), git=FakeGit(before=SHA))["status"], "noop")
        self.assertEqual(C.execute(rq("git.fetch", "", dict(ref="main", sha="b" * 40), CODE), False, Fake(), git=FakeGit())["status"], "conflict")
        r = C.execute(rq("git.fetch", "", dict(ref="gone"), CODE), False, Fake(), git=FakeGit(fetch_err="fatal: couldn't find remote ref refs/heads/gone")); self.assertEqual(r["status"], "failed"); self.assertIn("couldn't find remote ref", r["detail"]["error"])
        with self.assertRaises(C.Transient): C.execute(rq("git.fetch", "", dict(ref="main"), CODE), False, Fake(), git=FakeGit(fetch_err="fatal: unable to access: Could not resolve host"))
    def test_git_fetch_dry_run_runs_no_git(self):
        def boom(a): raise AssertionError("git called in dry mode")
        r = C.execute(rq("git.fetch", "", dict(ref="main"), CODE), True, Fake(), git=boom); self.assertEqual(r["status"], "dry_run"); self.assertTrue(any("fetch" in w for w in r["detail"]["would"]))
    def test_pr_diff_reads_files_via_shared_transport_only(self):
        files = [dict(filename="a.py", status="modified", additions=3, deletions=1, changes=4, patch="@@ -1 +1 @@\n-x\n+y"), dict(filename="b.png", status="added", additions=0, deletions=0, changes=0), dict(filename="n.py", previous_filename="o.py", status="renamed", additions=1, deletions=0, changes=1, patch="@@\n+z")]
        f = Fake({("GET", "repos/%s/pulls/7/files" % CODE): (200, files), ("GET", "repos/%s/pulls/7" % CODE): (200, dict(number=7, head=dict(sha=SHA)))})
        r = C.execute(rq("pr.diff", "7", {}, CODE), False, f); d = r["detail"]
        self.assertEqual(r["status"], "done"); self.assertEqual(f.writes(), []); self.assertEqual((d["files"], d["additions"], d["deletions"], d["changed_lines"], d["head_sha"]), (3, 4, 1, 5, SHA))
        doc = d["_data"]["prdiff.7"]; self.assertIn("diff --git a/a.py b/a.py", doc["body"]); self.assertIn("+y", doc["body"]); self.assertIn("(no patch: binary", doc["body"]); self.assertIn("diff --git a/o.py b/n.py", doc["body"]); self.assertEqual(doc["comments"][2]["previous_filename"], "o.py")
        r = C.execute(rq("pr.diff", "7", dict(max_chars=1000), CODE), False, Fake({("GET", "repos/%s/pulls/7/files" % CODE): (200, [dict(filename="a", patch="x" * 5000, additions=1, deletions=0)]), ("GET", "repos/%s/pulls/7" % CODE): (200, dict(number=7, head=dict(sha=SHA)))}))
        self.assertTrue(r["detail"]["truncated"]); self.assertEqual(len(r["detail"]["_data"]["prdiff.7"]["body"]), 1000)
    def test_pr_diff_dry_and_validation(self):
        f = Fake(); r = C.execute(rq("pr.diff", "7", {}, CODE), True, f); self.assertEqual((f.calls, r["status"]), ([], "dry_run"))
        for bad in (dict(op="pr.diff", target="x"), dict(op="pr.diff", target="7", payload=dict(max_chars=5))):
            with self.assertRaises(Q.Invalid): Q.validate(Q.request(bad["op"], CODE, bad["target"], bad.get("payload", {}), "wanda"))
    def test_pr_diff_store_through_handle_is_a_read(self):
        # a read op changes nothing in the ledger (no ledger step, no fix_log) and is recorded done
        kv = KV({7: rec(7, 1)}); stored = {}
        async def fake_store(data, res): stored.update(data)
        o = C.store_rows; C.store_rows = fake_store
        try:
            f = Fake({("GET", "repos/%s/pulls/7/files" % CODE): (200, [dict(filename="a", patch="p", additions=1, deletions=0)]), ("GET", "repos/%s/pulls/7" % CODE): (200, dict(number=7, head=dict(sha=SHA)))})
            m, _ = self.handle(rq("pr.diff", "7", {}, CODE), kv, f)
        finally: C.store_rows = o
        self.assertTrue(m.acked); self.assertIn("prdiff.7", stored); self.assertEqual(kv.writes, 0); self.assertEqual(f.writes(), [])
    def test_allow_lists(self):
        for op, tgt, pl, repo in (("git.fetch", "", dict(ref="main"), CODE), ("pr.diff", "7", {}, CODE), ("ledger.release", "5", dict(release="1.3.5"), PLAN)):
            Q.validate(Q.request(op, repo, tgt, pl, "jarvis"))
            with self.assertRaises(Q.Invalid): Q.validate(Q.request(op, repo, tgt, pl, "stranger"))
        p = self.d + "/allow.json"; json.dump({"git.fetch": ["stranger"]}, open(p, "w")); self.assertTrue(Q.allowed("git.fetch", "Stranger", p)); self.assertFalse(Q.allowed("git.fetch", "jarvis", p)); self.assertTrue(Q.allowed("pr.diff", "jarvis", p))
        self.assertFalse(Q.allowed("issue.comment", "anyone", p)); self.assertTrue(Q.allowed("git.fetch", "jarvis", self.d + "/missing.json"))
class D2(Base):
    def go(self, kv, op, row, payload=None, by="wanda", dry=False, key=None, reason="because", **kw):
        req = rq(op, str(row), payload, by=by, reason=reason, key=key)
        return run(C.execute_ledger(req, dry, opener_for(kv), self.log, NOW, **kw)), req
    def test_release_own_sizereason_mirrorpr_write_row_with_requester_as_writer(self):
        kv = KV({5: rec(5, 3, gh_state=dict(issue_state="open", labels=[], pr=77))})
        r, _ = self.go(kv, "ledger.release", 5, dict(release="1.3.7")); self.assertEqual(r["status"], "done"); d = kv.row(5); self.assertEqual(d["release"], "1.3.7"); self.assertEqual((d["fix_log"][-1]["cmd"], d["fix_log"][-1]["by"]), ("release", "wanda")); self.assertIn("[dume ", d["fix_log"][-1]["reason"])
        r, _ = self.go(kv, "ledger.own", 5, dict(owner="Cap"), by="jarvis"); self.assertEqual((r["status"], kv.row(5)["owner"], kv.row(5)["fix_log"][-1]["by"]), ("done", "cap", "jarvis"))
        r, _ = self.go(kv, "ledger.sizereason", 5, dict(reason="500 lines, one table")); self.assertEqual((r["status"], kv.row(5)["size_reason"]), ("done", "500 lines, one table"))
        r, _ = self.go(kv, "ledger.mirrorpr", 5); self.assertEqual((r["status"], kv.row(5)["pr"]), ("done", 77))
        self.assertEqual(len(kv.row(5)["fix_log"]), 4)
    def test_sizereason_clear_sets_null_logs_and_empty_reason_stays_refused(self):
        kv = KV({5: rec(5, 3, size_reason="D2 test")})
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.sizereason", PLAN, "5", dict(reason="  "), "wanda"))   # a plain empty reason stays refused
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.sizereason", PLAN, "5", dict(clear="yes"), "wanda"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.sizereason", PLAN, "5", dict(clear=True, reason="x"), "wanda"))
        r, _ = self.go(kv, "ledger.sizereason", 5, dict(clear=True), reason="", dry=True); self.assertEqual(r["status"], "dry_run"); self.assertEqual(kv.row(5)["size_reason"], "D2 test")
        r, _ = self.go(kv, "ledger.sizereason", 5, dict(clear=True), reason=""); d = kv.row(5)
        self.assertEqual(r["status"], "done"); self.assertIn("size_reason", d); self.assertIsNone(d["size_reason"]); self.assertEqual((d["fix_log"][-1]["cmd"], d["fix_log"][-1]["by"], d["fix_log"][-1]["old"], d["fix_log"][-1]["new"]), ("sizereason", "wanda", dict(size_reason="D2 test"), dict(size_reason=None)))
        self.assertIn("\tsizereason\trow 5\tby wanda\t", open(self.log).read())
        r, _ = self.go(kv, "ledger.sizereason", 5, dict(clear=True), reason="", key="other"); self.assertEqual(r["status"], "noop")   # already null
    def test_sizereason_clear_ledger_cmds_checks(self):
        out = []; kv = KV({5: rec(5, 3, size_reason="x")})
        self.assertEqual(run(ledger_cmds.run("sizereason", ["5", "--clear", "--reason", "x", "--by", "wanda", "--apply"], opener=opener_for(kv), out=out.append, log_path=self.log, now=NOW)), 1)
        self.assertEqual(run(ledger_cmds.run("sizereason", ["5", "--clear", "--apply"], opener=opener_for(kv), out=out.append, log_path=self.log, now=NOW)), 1)   # --by required
        self.assertEqual(run(ledger_cmds.run("sizereason", ["5", "--reason", "", "--by", "wanda", "--apply"], opener=opener_for(kv), out=out.append, log_path=self.log, now=NOW)), 1)
        self.assertEqual(kv.row(5)["size_reason"], "x"); self.assertEqual(kv.writes, 0)
    def test_fixes_log_line_written_by_guard_with_requester(self):
        kv = KV({5: rec(5, 3)}); self.go(kv, "ledger.release", 5, dict(release="1.3.7"), by="romanoff"); L = open(self.log).read(); self.assertIn("\trelease\trow 5\tby romanoff\t", L); self.assertIn("release 1.3.4 -> 1.3.7", L)
    def test_correct_same_checks_as_cli_and_exact_version_rule(self):
        kv = KV({5: rec(5, 3, release="1.3"), 6: rec(6, 3, release="1.3.6"), 7: rec(7, 3, pin=dict(stage=3, by="x", ts=1, reason="r"))}, extra={"_keeper_rel": dict(tags=["v1.3.6", "v1.3.5"])})
        r, _ = self.go(kv, "ledger.correct", 5, dict(stage=8)); self.assertEqual(r["status"], "failed"); self.assertIn("not an exact version", r["detail"]["error"]); self.assertEqual(kv.row(5)["stage"], 3)
        r, _ = self.go(kv, "ledger.correct", 6, dict(stage=8)); self.assertEqual((r["status"], kv.row(6)["stage"], kv.row(6)["gh_state"]["tag"], kv.row(6)["src"]), ("done", 8, "v1.3.6", "release.json"))
        r, _ = self.go(kv, "ledger.correct", 7, dict(stage=4)); self.assertEqual(r["status"], "failed"); self.assertIn("pinned", r["detail"]["error"])
        r, _ = self.go(kv, "ledger.correct", 7, dict(stage=4, pin=True)); self.assertEqual((r["status"], kv.row(7)["pin"]["stage"]), ("done", 4))
        r, _ = self.go(kv, "ledger.correct", 99, dict(stage=2)); self.assertEqual(r["status"], "failed"); self.assertIn("not in the ledger", r["detail"]["error"])
        for bad in (dict(stage=9), dict(stage="x"), dict(stage=True), {}):
            with self.assertRaises(Q.Invalid): rq("ledger.correct", "5", bad, reason="r")
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.correct", PLAN, "5", dict(stage=2), "wanda", reason=""))
    def test_same_result_as_the_ledger_cli_path(self):
        a, b = KV({5: rec(5, 3)}), KV({5: rec(5, 3)}); self.go(a, "ledger.correct", 5, dict(stage=4), reason="reads passed", by="wanda")
        out = []; rc = run(ledger_cmds.run("correct", ["5", "4", "--by", "wanda", "--reason", "reads passed [dume %s]" % rq("ledger.correct", "5", dict(stage=4), reason="reads passed")["key"][:12], "--apply"], opener=opener_for(b), out=out.append, log_path=self.d + "/x.log", now=NOW))
        ra, rb = a.row(5), b.row(5); self.assertEqual(rc, 0)
        for k in ("stage", "src", "by", "release", "owner"): self.assertEqual(ra[k], rb[k], k)
        self.assertEqual(ra["fix_log"][-1]["new"], rb["fix_log"][-1]["new"])
    def test_validation_and_idempotent_replay_and_dry(self):
        kv = KV({5: rec(5, 3)})
        for op, pl in (("ledger.release", dict(release="x")), ("ledger.release", {}), ("ledger.own", dict(owner="nobody")), ("ledger.sizereason", {})):
            with self.assertRaises(Q.Invalid): Q.validate(Q.request(op, PLAN, "5", pl, "wanda"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.release", CODE, "5", dict(release="1.3.5"), "wanda"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.release", PLAN, "x", dict(release="1.3.5"), "wanda"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("batch", PLAN, "5", dict(steps=[dict(op="ledger.release", payload=dict(release="1.3.5"))]), "wanda"))
        r, _ = self.go(kv, "ledger.release", 5, dict(release="1.3.9"), dry=True); self.assertEqual(r["status"], "dry_run"); self.assertEqual(kv.row(5)["release"], "1.3.4"); self.assertEqual(kv.writes, 0)
        self.go(kv, "ledger.release", 5, dict(release="1.3.9")); r, _ = self.go(kv, "ledger.release", 5, dict(release="1.3.9"), key="other"); self.assertEqual(r["status"], "noop"); self.assertEqual(len(kv.row(5)["fix_log"]), 1)
    def test_unreadable_ledger_and_cas_conflict_are_transient_not_final(self):
        with self.assertRaises(C.Transient): run(C.execute_ledger(rq("ledger.release", "5", dict(release="1.3.9")), False, opener_for(KV(), fail_open=True), self.log, NOW))
        kv = KV({5: rec(5, 3)}); kv.fail_update = True
        with self.assertRaises(C.Transient): run(C.execute_ledger(rq("ledger.release", "5", dict(release="1.3.9")), False, opener_for(kv), self.log, NOW))
        self.assertEqual(kv.row(5)["release"], "1.3.4")
    def test_through_handle_done_then_replay_same_key_applied_once(self):
        kv = KV({5: rec(5, 3)}); req = rq("ledger.release", "5", dict(release="1.3.9"), key="op-rel-1", reason="r"); m, gh = self.handle(req, kv)
        self.assertTrue(m.acked); self.assertEqual(self.js.result("op-rel-1")["status"], "done"); self.assertEqual(gh.calls, []); self.assertEqual(len(kv.row(5)["fix_log"]), 1)
        m2, _ = self.handle(req, kv); self.assertTrue(m2.acked); self.assertEqual(len(kv.row(5)["fix_log"]), 1); self.assertEqual(kv.writes, 1)
class D6(Base):
    def test_queued_recorded_on_publish_and_never_overwrites_a_result(self):
        req = rq("issue.comment", "5", dict(body="x"), key="req-1"); run(Q.publish(self.js, req)); self.assertEqual(self.js.statuses("req-1"), ["queued"]); self.assertEqual(len(self.js.sent), 1)
        self.js.last[Q.result_subject("req-1")] = dict(key="req-1", status="done"); run(Q.publish(self.js, req)); self.assertEqual(self.js.result("req-1")["status"], "done")
        self.assertEqual(Q.STATUSES[:4], ("queued", "running", "done", "noop")); self.assertIn("github_done_ledger_pending", Q.STATUSES)
    def test_generated_id_is_stable_client_id_wins(self):
        a = Q.request("issue.close", PLAN, "5", {}, "w"); b = Q.request("issue.close", PLAN, "5", {}, "w"); self.assertEqual(a["key"], b["key"]); self.assertEqual(Q.request("issue.close", PLAN, "5", {}, "w", key="mine-1")["key"], "mine-1")
    def test_happy_path_queued_running_done_and_same_id_applied_once(self):
        kv = KV({5: rec(5, 1)}); req = rq("issue.comment", "5", dict(body="hi"), key="c1"); run(Q.publish(self.js, req)); gh = Fake({("POST", "repos"): (201, dict(id=9, html_url="u"))})
        m, _ = self.handle(req, kv, gh); self.assertTrue(m.acked); self.assertEqual(self.js.statuses("c1"), ["queued", "running", "done"]); self.assertEqual(len(gh.writes()), 1)
        self.assertEqual([x["new"]["key"] for x in kv.row(5)["fix_log"]], ["c1"])
        m2, _ = self.handle(req, kv, gh, n=2); self.assertTrue(m2.acked); self.assertEqual(len(gh.writes()), 1); self.assertEqual(len(kv.row(5)["fix_log"]), 1)
    def test_reversible_preflight_failure_applies_nothing_and_stays_queued_with_reason(self):
        kv = KV({5: rec(5, 1)}); kv.fail_get = True; req = rq("issue.label.add", "5", dict(labels=["a"]), key="l1"); gh = Fake({("GET", "repos"): (200, dict(labels=[]))})
        m, _ = self.handle(req, kv, gh); self.assertEqual(gh.calls, []); self.assertTrue(m.naked); r = self.js.result("l1"); self.assertEqual(r["status"], "queued"); self.assertIn("nothing applied", r["detail"]["reason"]); self.assertEqual(self.st["attempts"]["l1"], 1)
    def test_reversible_ledger_step_failure_reverts_github_and_requeues(self):
        for op, pl, cur, undo in (("issue.label.add", dict(labels=["a"]), dict(), "DELETE"), ("issue.label.remove", dict(labels=["a"]), dict(labels=["a"]), "POST"), ("issue.close", dict(reason="completed"), dict(state="open"), "PATCH"), ("issue.body.edit", dict(body="NEW"), dict(body="OLD"), "PATCH")):
            kv = KV({5: rec(5, 1)}); kv.fail_update = True; self.js = JS(); self.st = dict(attempts={}, hold_until=0, hold_why=""); gh = StateGH(**cur)
            m, _ = self.handle(rq(op, "5", pl, key="k-" + op), kv, gh); w = gh.writes(); self.assertEqual(len(w), 2, op); self.assertEqual(w[1][0], undo, op); self.assertTrue(m.naked and not m.acked, op)
            r = self.js.result("k-" + op); self.assertEqual(r["status"], "queued", op); self.assertIn("reverted", r["detail"]["reason"])
            if op == "issue.body.edit": self.assertEqual((w[1][2], gh.body), ({"body": "OLD"}, "OLD"))
            if op.startswith("issue.label"): self.assertEqual(gh.labels, set(cur.get("labels", ())))
            if op == "issue.close": self.assertEqual((w[1][2], gh.state), ({"state": "open"}, "open"))
            self.assertEqual(kv.row(5).get("fix_log"), None)
    def test_reversible_gives_up_after_max_tries_as_failed_with_reason(self):
        kv = KV({5: rec(5, 1)}); kv.fail_get = True; req = rq("issue.label.add", "5", dict(labels=["a"]), key="l2"); self.st["attempts"]["l2"] = C.MAXTRY - 1
        m, _ = self.handle(req, kv, Fake()); r = self.js.result("l2"); self.assertEqual(r["status"], "failed"); self.assertIn("gave up", r["detail"]["error"]); self.assertTrue(m.acked)
    def test_irreversible_comment_ledger_failure_is_github_done_ledger_pending_then_retried_without_github(self):
        kv = KV({5: rec(5, 1)}); req = rq("issue.comment", "5", dict(body="hi"), key="c2"); gh = Fake({("POST", "repos"): (201, dict(id=9, html_url="u"))})
        # preflight passes (read ok), the ledger write fails afterwards
        kv.fail_update = True; m, _ = self.handle(req, kv, gh); r = self.js.result("c2")
        self.assertEqual(r["status"], "github_done_ledger_pending"); self.assertEqual(r["detail"]["github_status"], "done"); self.assertEqual(r["detail"]["comment_id"], 9); self.assertTrue(m.naked and not m.acked); self.assertEqual(len(gh.writes()), 1)
        kv.fail_update = True; m2, _ = self.handle(req, kv, gh, n=2); self.assertEqual(len(gh.writes()), 1); self.assertEqual(self.js.result("c2")["status"], "github_done_ledger_pending"); self.assertTrue(m2.naked)
        kv.fail_update = False; m3, _ = self.handle(req, kv, gh, n=3); r = self.js.result("c2")
        self.assertEqual(r["status"], "done"); self.assertEqual(r["detail"]["comment_id"], 9); self.assertNotIn("github_status", r["detail"]); self.assertTrue(m3.acked); self.assertEqual(len(gh.writes()), 1, "GitHub must never be repeated"); self.assertEqual([x["new"]["key"] for x in kv.row(5)["fix_log"]], ["c2"])
        m4, _ = self.handle(req, kv, gh, n=4); self.assertTrue(m4.acked); self.assertEqual(len(gh.writes()), 1); self.assertEqual(len(kv.row(5)["fix_log"]), 1)
        self.assertEqual(self.js.statuses("c2"), ["running", "github_done_ledger_pending", "github_done_ledger_pending", "done"])
    def test_pending_retry_never_gives_up_and_unreadable_ledger_keeps_pending(self):
        kv = KV({5: rec(5, 1)}); req = rq("issue.comment", "5", dict(body="hi"), key="c3"); gh = Fake({("POST", "repos"): (201, dict(id=9))}); kv.fail_update = True; self.handle(req, kv, gh)
        for i in range(C.MAXTRY + 3): m, _ = self.handle(req, kv, gh, n=i + 2); self.assertTrue(m.naked)
        self.assertEqual(self.js.result("c3")["status"], "github_done_ledger_pending"); self.assertEqual(len(gh.writes()), 1); self.assertLessEqual(m.delay, C.BACKOFF[-1])
    def test_merge_with_row_pending_when_ledger_fails_and_done_when_ok(self):
        pl = dict(sha=SHA, row=5); gh = lambda: Fake({("GET", "repos/%s/pulls/9" % CODE): (200, dict(number=9, state="open", head=dict(sha=SHA), title="T")), ("PUT", "repos"): (200, dict(merged=True, sha="m" * 40))})
        kv = KV({5: rec(5, 5)}); kv.fail_update = True; g = gh(); m, _ = self.handle(rq("pr.merge", "9", pl, CODE, key="m1"), kv, g)
        self.assertEqual(self.js.result("m1")["status"], "github_done_ledger_pending"); self.assertEqual(len([w for w in g.writes() if w[0] == "PUT"]), 1)
        kv.fail_update = False; m2, _ = self.handle(rq("pr.merge", "9", pl, CODE, key="m1"), kv, g, n=2); self.assertEqual(self.js.result("m1")["status"], "done"); self.assertEqual(self.js.result("m1")["detail"]["merge_sha"], "m" * 40); self.assertEqual(len([w for w in g.writes() if w[0] == "PUT"]), 1)
        kv2 = KV({5: rec(5, 5)}); g2 = gh(); self.handle(rq("pr.merge", "9", pl, CODE, key="m2"), kv2, g2); self.assertEqual(self.js.result("m2")["status"], "done"); self.assertEqual(kv2.row(5)["fix_log"][-1]["cmd"], "dume:pr.merge")
        kv3 = KV(); g3 = gh(); self.handle(rq("pr.merge", "9", dict(sha=SHA), CODE, key="m3"), kv3, g3); self.assertEqual(self.js.result("m3")["status"], "done"); self.assertEqual(kv3.writes, 0)   # no row given: no ledger step
    def test_failed_github_step_applies_no_ledger_change(self):
        kv = KV({5: rec(5, 1)}); gh = Fake({("POST", "repos"): C.Fatal(404, "HTTP 404 nf")}); m, _ = self.handle(rq("issue.comment", "5", dict(body="x"), key="f1"), kv, gh)
        self.assertEqual(self.js.result("f1")["status"], "failed"); self.assertTrue(m.acked); self.assertEqual(kv.writes, 0)
    def test_row_not_in_ledger_is_not_a_failure(self):
        kv = KV(); gh = Fake({("POST", "repos"): (201, dict(id=1))}); m, _ = self.handle(rq("issue.comment", "5", dict(body="x"), key="n1"), kv, gh); self.assertEqual(self.js.result("n1")["status"], "done")
    def test_transient_github_error_requeues_with_reason(self):
        kv = KV({5: rec(5, 1)}); gh = Fake({("POST", "repos"): C.Transient("HTTP 502")}); m, _ = self.handle(rq("issue.comment", "5", dict(body="x"), key="t1"), kv, gh); r = self.js.result("t1"); self.assertEqual(r["status"], "queued"); self.assertIn("502", r["detail"]["reason"]); self.assertTrue(m.naked)
    def test_ledger_ops_have_no_github_step_and_audit_lines_written(self):
        kv = KV({5: rec(5, 1)}); self.handle(rq("ledger.own", "5", dict(owner="stark"), key="o1"), kv); L = [json.loads(x) for x in open(C.AUDIT)]; self.assertTrue(any(x["key"] == "o1" and x["status"] == "done" and x["gh_calls"] == 0 for x in L))
class D1Multi(Base):
    """22-11 multi-ref git.fetch: one request, one git fetch, several refspecs."""
    def many(s, refs, **kw): return rq("git.fetch", "", dict(refs=refs, **kw), CODE)
    def test_multi_ref_builds_one_fetch_command(self):
        g = FakeGit(); r = C.execute(s_many(["main", "pull/2139/head", "pull/7/head", "refs/heads/feature/x"]), False, Fake(), git=g)
        self.assertEqual(r["status"], "done"); fetches = [c for c in g.calls if "fetch" in c]; self.assertEqual(len(fetches), 1)
        for spec in ("+refs/heads/main:refs/mirror/heads/main", "+refs/pull/2139/head:refs/mirror/pull/2139", "+refs/pull/7/head:refs/mirror/pull/7", "+refs/heads/feature/x:refs/mirror/heads/feature/x"): self.assertIn(spec, fetches[0])
        for flag in ("--no-tags", "--no-write-fetch-head"): self.assertIn(flag, fetches[0])
        for c in g.calls:
            for bad in ("push", "--prune", "--force", "-f", "--delete", "update-ref", "branch", "remote"): self.assertNotIn(bad, c)
        d = r["detail"]; self.assertEqual((d["count"], d["changed"]), (4, 4)); self.assertEqual([x["local_ref"] for x in d["refs"]][:2], ["refs/mirror/heads/main", "refs/mirror/pull/2139"]); self.assertTrue(all(x["sha"] == SHA and x["status"] == "done" for x in d["refs"]))
    def test_multi_ref_noop_when_all_unchanged_and_duplicates_collapse(self):
        r = C.execute(s_many(["main", "refs/heads/main", "main"]), False, Fake(), git=FakeGit(before=SHA)); self.assertEqual(r["status"], "noop"); self.assertEqual(r["detail"]["count"], 1)
    def test_multi_ref_bad_ref_rejected(self):
        for bad in (["main", "../x"], ["main", "--upload-pack=x"], ["pull/x/head"], ["a b"], [""], ["main", 5], ["x.lock"], "main", [], {}):
            with self.assertRaises(Q.Invalid, msg=str(bad)): Q.validate(Q.request("git.fetch", CODE, "", dict(refs=bad), "jarvis"))
        for bad in (dict(refs=["main"], ref="main"), dict(refs=["main"], sha=SHA)):
            with self.assertRaises(Q.Invalid): Q.validate(Q.request("git.fetch", CODE, "", bad, "jarvis"))
    def test_multi_ref_cap_enforced(self):
        ok = ["b%d" % i for i in range(Q.GIT_FETCH_MAX_REFS)]; Q.validate(Q.request("git.fetch", CODE, "", dict(refs=ok), "jarvis"))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("git.fetch", CODE, "", dict(refs=ok + ["one-more"]), "jarvis"))
        self.assertEqual(Q.GIT_FETCH_MAX_REFS, 120)
    def test_multi_ref_failure_and_dry_run(self):
        r = C.execute(s_many(["main", "gone"]), False, Fake(), git=FakeGit(fetch_err="fatal: couldn't find remote ref refs/heads/gone")); self.assertEqual(r["status"], "failed")
        with self.assertRaises(C.Transient): C.execute(s_many(["main"]), False, Fake(), git=FakeGit(fetch_err="fatal: unable to access: Could not resolve host"))
        def boom(a): raise AssertionError("git called in dry mode")
        r = C.execute(s_many(["main", "pull/9/head"]), True, Fake(), git=boom); self.assertEqual(r["status"], "dry_run")
    def test_single_ref_form_unchanged(self):
        g = FakeGit(); r = C.execute(rq("git.fetch", "", dict(ref="feature/x", sha=SHA), CODE), False, Fake(), git=g)
        self.assertEqual((r["status"], r["detail"]["sha"], r["detail"]["local_ref"]), ("done", SHA, "refs/mirror/heads/feature/x")); self.assertNotIn("refs", r["detail"])
        self.assertEqual(len([c for c in g.calls if "fetch" in c]), 1)
    def test_cli_reexec_guard_present(self):
        src = open(os.path.join(os.path.expanduser("~"), "wo", "dume_cli.py")).read(); self.assertIn("os.execv(_VPY", src); self.assertIn("venv", src)
def s_many(refs, **kw): return rq("git.fetch", "", dict(refs=refs, **kw), CODE)
if __name__ == "__main__": unittest.main()
