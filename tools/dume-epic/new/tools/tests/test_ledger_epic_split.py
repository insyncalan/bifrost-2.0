"""ledger.epic_split (row 1726): title form, parts rules, unknown fields, repeat, replay, op registered in LEDGER_OPS / OPS / the CLI / the consumer.
Stubs only: in-memory KV, fake queue. No GitHub, no NATS, no real ledger row. Root = EPIC_SPLIT_ROOT, else the repo root two folders above tests/."""
import asyncio, io, json, os, sys, tempfile, unittest, contextlib
ROOT = os.environ.get("EPIC_SPLIT_ROOT") or os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
import dume_queue as Q, ledger_cmds
try: import dume_consumer as C
except Exception: C = None
PLAN, CODE = Q.REPOS["plan"], Q.REPOS["code"]; NOW = 1_800_000_000
GOOD = "Epic - 3 Features Draft with AI"
def run(c): return asyncio.run(c)
class E:
    def __init__(s, k, v, r): s.key, s.value, s.revision = k, v, r
class KV:
    def __init__(s, rows): s.seq = 0; s.h = {}; s.writes = 0; [s._add(str(k), json.dumps(v).encode()) for k, v in rows.items()]
    def _add(s, k, v): s.seq += 1; s.h.setdefault(k, []).append(E(k, v, s.seq))
    async def get(s, k):
        if k not in s.h: raise KeyError(k)
        return s.h[k][-1]
    async def update(s, k, v, last=None):
        if s.h[k][-1].revision != last: raise RuntimeError("wrong last sequence")
        s.writes += 1; s._add(k, v)
    def row(s, k): return json.loads(s.h[str(k)][-1].value)
class NC:
    async def close(self): pass
def opener(kv):
    async def o(): return NC(), kv
    return o
def rec(row, stage=1, **kw):
    d = dict(row=row, stage=stage, release="1.3.4", title="T", owner="", pr=None, hold="", src="open issue", by="ledger", ts=NOW - 100, gh_state=dict(issue_state="open", labels=[])); d.update(kw); return d
def argv(row, title=GOOD, parts="11,12,13", by="wanda", apply=True):
    return [str(row), "--by", by, "--title", title, "--parts", parts] + (["--apply"] if apply else [])
def cmd(kv, a):
    out = []; rc = run(ledger_cmds.run("epic_split", a, opener=opener(kv), out=out.append, log_path=tempfile.mkdtemp() + "/fixes.log", now=NOW)); return rc, " | ".join(out)
def req(row=5, title=GOOD, parts=(11, 12, 13), by="wanda", repo=PLAN, **extra):
    p = dict(title=title, parts=list(parts)); p.update(extra); return Q.request("ledger.epic_split", repo, str(row), p, by)
def refused(t, r):
    try: Q.validate(r)
    except Q.Invalid as e: t.assertIn("epic_split refused", str(e)); return str(e)
    t.fail("accepted: %r" % (r["payload"],))
class Validate(unittest.TestCase):
    def test_registered_in_ops_and_ledger_ops_and_allow_list(self):
        self.assertIn("ledger.epic_split", Q.OPS); self.assertIn("ledger.epic_split", Q.LEDGER_OPS); self.assertIn("ledger.epic_split", Q.ALLOW_DEFAULT)
        self.assertEqual(Q.validate(req())["op"], "ledger.epic_split")
        with self.assertRaises(Q.Invalid): Q.validate(req(by="stranger"))
    def test_title_form_accepted(self):
        for t, n in ((GOOD, 3), ("Epic - 2 Features x", 2), ("Epic - 12 Features Split the board (stage 0 batch)", 12)):
            Q.validate(req(title=t, parts=range(100, 100 + n)))
    def test_title_form_refused(self):
        for t in ("", "   ", None, 5, "Epic - 3 Features", "Epic - 3 Features ", "Epic - 3 features x", "epic - 3 Features x", "Epic 3 Features x", "Epic - three Features x", "Epic - 0 Features x",
                  "Epic - 03 Features x", "Epic -  3 Features x", "Epic - 3  Features x", "Epic - 3 Features x ", " Epic - 3 Features x", "Epic - 3 Features x\ny", "Feature - 3 Features x", "x" * 300, "Epic - -3 Features x", "Epic - 3 Feature x", "Epic - 3 Featuress x"):
            refused(self, req(title=t))
    def test_title_count_must_match_parts(self):
        refused(self, req(title="Epic - 4 Features x"))
        refused(self, req(title="Epic - 2 Features x"))   # 3 parts, title says 2
    def test_one_part_is_not_an_epic(self):
        refused(self, req(title="Epic - 1 Features x", parts=(11,)))
        refused(self, req(title="Epic - 2 Features x", parts=(11,)))
    def test_parts_empty_or_wrong_type_refused(self):
        for parts in ([], None, "11,12,13", 5, {"a": 1}):
            r = req(); r["payload"]["parts"] = parts; refused(self, r)
        r = req(); del r["payload"]["parts"]; refused(self, r)
        r = req(); del r["payload"]["title"]; refused(self, r)
    def test_parts_duplicate_refused(self): refused(self, req(title="Epic - 3 Features x", parts=(11, 12, 11)))
    def test_parts_not_whole_positive_numbers_refused(self):
        for bad in (0, -4, "12", 1.5, True, None):
            refused(self, req(title="Epic - 2 Features x", parts=(11, bad)))
    def test_epic_number_not_in_parts(self):
        refused(self, req(row=12)); Q.validate(req(row=14))
    def test_target_must_be_a_row_number_and_plan_repo(self):
        with self.assertRaises(Q.Invalid): Q.validate(req(row="x"))
        with self.assertRaises(Q.Invalid): Q.validate(req(repo=CODE))
    def test_unknown_fields_refused(self):
        for k in ("reason", "extra", "stage", "owner", "clear"): refused(self, req(**{k: "x"}))
    def test_not_allowed_inside_a_batch(self):
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("batch", PLAN, "5", dict(steps=[dict(op="ledger.epic_split", payload=dict(title=GOOD, parts=[1, 2, 3]))]), "wanda"))
class Plan(unittest.TestCase):
    def test_writes_event_and_fix_log_once(self):
        kv = KV({5: rec(5)}); rc, out = cmd(kv, argv(5)); self.assertEqual(rc, 0, out); d = kv.row(5)
        self.assertEqual(d["epic_split"], dict(event="EPIC_SPLIT", epic=5, title=GOOD, parts=[11, 12, 13], by="wanda", ts=NOW))
        self.assertEqual(len(d["fix_log"]), 1); self.assertEqual((d["fix_log"][0]["cmd"], d["fix_log"][0]["by"]), ("epic_split", "wanda")); self.assertEqual(d["stage"], 1); self.assertEqual(d["release"], "1.3.4")
    def test_dry_run_writes_nothing(self):
        kv = KV({5: rec(5)}); rc, out = cmd(kv, argv(5, apply=False)); self.assertEqual(rc, 0); self.assertIn("DRY RUN", out); self.assertEqual(kv.writes, 0); self.assertNotIn("epic_split", kv.row(5))
    def test_repeat_identical_call_adds_nothing_and_says_already(self):
        kv = KV({5: rec(5)}); cmd(kv, argv(5)); before = kv.row(5); rc, out = cmd(kv, argv(5, by="jarvis"))
        self.assertEqual(rc, 1); self.assertIn("already", out); self.assertEqual(kv.row(5), before); self.assertEqual(kv.writes, 1)
    def test_replay_of_the_stored_event_is_refused_the_same_way(self):
        ev = dict(event="EPIC_SPLIT", epic=5, title=GOOD, parts=[11, 12, 13], by="wanda", ts=NOW - 50)
        kv = KV({5: rec(5, epic_split=ev)}); rc, out = cmd(kv, argv(5)); self.assertEqual((rc, kv.writes, kv.row(5)["epic_split"]), (1, 0, ev)); self.assertIn("already", out)
    def test_different_split_is_not_written_over_the_first(self):
        kv = KV({5: rec(5)}); cmd(kv, argv(5)); first = kv.row(5)["epic_split"]
        for a in (argv(5, parts="11,12,14"), argv(5, parts="13,12,11"), argv(5, title="Epic - 3 Features Other")):
            rc, out = cmd(kv, a); self.assertEqual(rc, 1); self.assertNotIn("already", out)
        self.assertEqual(kv.row(5)["epic_split"], first); self.assertEqual(kv.writes, 1)
    def test_plan_refuses_what_the_validator_refuses(self):
        for a in (argv(5, title="Epic - 3 Features"), argv(5, title="Epic - 2 Features x", parts="11,11"), argv(5, title="Epic - 2 Features x", parts="5,11"), argv(5, title="Epic - 2 Features x", parts=""),
                  argv(5, parts="11,x,13"), argv(5, title="Epic - 4 Features x"), ["5", "--title", GOOD, "--parts", "1,2,3"], ["5", "--by", "wanda", "--parts", "1,2,3"], ["5", "--by", "wanda", "--title", GOOD]):
            kv = KV({5: rec(5)}); rc, out = cmd(kv, a); self.assertEqual(rc, 1, a); self.assertTrue(out.startswith("REFUSED"), out); self.assertEqual(kv.writes, 0)
    def test_row_not_in_ledger_refused(self):
        kv = KV({}); rc, out = cmd(kv, argv(5)); self.assertEqual(rc, 1); self.assertIn("not in the ledger", out)
    def test_other_ops_still_work(self):
        kv = KV({5: rec(5)}); out = []; rc = run(ledger_cmds.run("release", ["5", "release_x"], opener=opener(kv), out=out.append)); self.assertEqual(rc, 1)
        rc = run(ledger_cmds.run("release", ["5", "1.3.9", "--by", "w", "--apply"], opener=opener(kv), out=out.append, log_path=tempfile.mkdtemp() + "/l", now=NOW)); self.assertEqual((rc, kv.row(5)["release"]), (0, "1.3.9"))
@unittest.skipUnless(C, "dume_consumer not importable in this root (tower only)")
class Consumer(unittest.TestCase):
    def go(self, kv, payload, dry=False, key="k1", row=5):
        r = Q.request("ledger.epic_split", PLAN, str(row), payload, "wanda", "because", key); return run(C.execute_ledger(r, dry, opener(kv), tempfile.mkdtemp() + "/l", NOW))
    def test_done_then_same_call_is_noop_then_dry_run(self):
        kv = KV({5: rec(5)}); pl = dict(title=GOOD, parts=[11, 12, 13])
        r = self.go(kv, pl, dry=True); self.assertEqual((r["status"], kv.writes), ("dry_run", 0))
        r = self.go(kv, pl); self.assertEqual(r["status"], "done"); self.assertEqual(kv.row(5)["epic_split"]["parts"], [11, 12, 13])
        r = self.go(kv, pl, key="k2"); self.assertEqual(r["status"], "noop"); self.assertEqual((kv.writes, len(kv.row(5)["fix_log"])), (1, 1))
    def test_different_split_fails_not_noop(self):
        kv = KV({5: rec(5)}); self.go(kv, dict(title=GOOD, parts=[11, 12, 13])); r = self.go(kv, dict(title=GOOD, parts=[11, 12, 14]), key="k3"); self.assertEqual(r["status"], "failed")
class Cli(unittest.TestCase):
    def test_cli_builds_the_request_and_old_subcommands_still_build(self):
        import dume_cli as D
        sent = []
        async def conn(): return NC(), object()
        async def ens(js): pass
        async def pub(js, r): Q.validate(r); sent.append(r); return False
        async def wait(js, k, w=60, **kw): return dict(status="done", op="ledger.epic_split", repo=PLAN, target="5", key=k, detail={})
        o = (Q.connect, Q.ensure_stream, Q.publish, Q.wait_result); Q.connect, Q.ensure_stream, Q.publish, Q.wait_result = conn, ens, pub, wait
        try:
            with contextlib.redirect_stdout(io.StringIO()) as so:
                rc = run(D.go(["ledger", "epic_split", "5", "--title", GOOD, "--parts", "11,12,13", "--by", "wanda"])); rc2 = run(D.go(["ledger", "release", "5", "1.3.9", "--by", "wanda"]))
                rc3 = run(D.go(["ledger", "epic_split", "5", "--title", GOOD, "--parts", "11,x", "--by", "wanda"])); rc4 = run(D.go(["ledger", "epic_split", "5", "--title", "Epic - 3 Features", "--parts", "11,12,13", "--by", "wanda"]))
        finally: Q.connect, Q.ensure_stream, Q.publish, Q.wait_result = o
        self.assertEqual((rc, rc2, rc3, rc4), (0, 0, 1, 1)); self.assertEqual(len(sent), 2)
        self.assertEqual((sent[0]["op"], sent[0]["target"], sent[0]["payload"], sent[0]["requester"]), ("ledger.epic_split", "5", dict(title=GOOD, parts=[11, 12, 13]), "wanda")); self.assertEqual(sent[1]["op"], "ledger.release")
    def test_cli_help_and_ledger_py_list_the_command(self):
        import dume_cli as D; self.assertIn("epic_split", D.__doc__)
        self.assertIn('"epic_split"', open(os.path.join(ROOT, "ledger.py")).read())
if __name__ == "__main__": unittest.main()
