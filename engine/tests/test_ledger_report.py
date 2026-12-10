"""Row 2275 (tower half): Dum-E queue op `ledger.report`. A builder's report (branch, head, tests, waiting_on) sets entry_head and gate_results.builder_tests on the row
through ledger_cmds / ledger_guard.write and moves a row at stage 2 to stage 3, nothing else. The gate id builder_tests is already in engine/bifrost/gate_results.py (clark-plan #2275 repo half, PR #1157).
Base: the pinned live tower files (tower-patch/fixtures), the patches of rows 2263, 2264 and 2286, then tower-patch/dume_ledger_report.patch, applied to a temp copy with `patch -p1` (no fuzz, no offset).
Fake KV, a fake JetStream, no NATS, no GitHub, state paths in a temp dir. A missing `patch` program is an error, never a skip.
The ticket's counts were written on the tower of 08-12 (6 ledger ops, 65 ops): the live tower holds 9 ledger ops and 67 ops since rows 2263 and 2264, so ledger.report is the 10th ledger op and the 68th op; the pins below say so."""
import asyncio, contextlib, hashlib, importlib, io, json, os, shutil, subprocess, sys, tempfile, types, unittest

from test_ledger_setpr import BASE, KV, MODS, NOW, ROW, rd_b

HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch")
PATCHES = [os.path.join(TP, n) for n in ("dume_ledger_remove_dispose.patch", "dume_ledger_setpr.patch", "dume_ledger_setpr_replace_merged.patch", "dume_ledger_report.patch")]
H1, H2 = "a" * 40, "b" * 40
BR = "row-2244-report"
MODS2 = MODS + ("dume_cli",)


class Wrong(Exception): pass


class CKV(KV):
    """KV with a switch that makes every update a compare-and-set conflict"""
    always_conflict = False
    async def update(self, k, data, last=None):
        if self.always_conflict: raise RuntimeError("wrong last sequence")
        return await super().update(k, data, last)


class Res:
    def __init__(s, d): s.data = json.dumps(d).encode()


class JS:
    """fake JetStream: results by subject (history kept)"""
    def __init__(s, Q): s.Q, s.last, s.hist = Q, {}, []
    async def get_last_msg(s, stream, subj):
        if subj not in s.last: raise KeyError(subj)
        return Res(s.last[subj])
    async def publish(s, subj, data, headers=None):
        d = json.loads(data)
        if subj.startswith(s.Q.SUBJ_R): s.last[subj] = d; s.hist.append((d["key"], d["status"]))
        return types.SimpleNamespace(duplicate=False)


class Msg:
    def __init__(s, req): s.data = json.dumps(req).encode(); s.metadata = types.SimpleNamespace(num_delivered=1); s.acked = s.naked = s.termed = False
    async def ack(s): s.acked = True
    async def nak(s, delay=None): s.naked = True
    async def term(s): s.termed = True


class Report(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = {m: sys.modules.get(m) for m in MODS2}; c.path = list(sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (src, sha) in BASE.items():
            assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
            shutil.copy(src, os.path.join(c.tmp, name))
        for p in PATCHES:
            r = subprocess.run(["patch", "-p1", "-i", p], cwd=c.tmp, capture_output=True, text=True)
            assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, p + "\n" + r.stdout + r.stderr
        for m in MODS2: sys.modules.pop(m, None)
        sys.path.insert(0, c.tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.L = importlib.import_module("ledger_cmds"); c.CLI = importlib.import_module("dume_cli")

    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path
        for m in MODS2:
            sys.modules.pop(m, None)
            if c.saved[m] is not None: sys.modules[m] = c.saved[m]
        shutil.rmtree(c.tmp, ignore_errors=True)

    def setUp(self):
        self.log = os.path.join(self.tmp, "fixes-%s.log" % self.id().split(".")[-1])
        C, Q = self.C, self.Q; self.o = (C.AUDIT, C.LOGF, C.STATE, C.MIRROR, Q.mode)
        C.AUDIT, C.LOGF, C.STATE, C.MIRROR = self.log + ".audit", self.log + ".log", self.log + ".state", self.log + ".mirror"; Q.mode = lambda: "live"
    def tearDown(self): self.C.AUDIT, self.C.LOGF, self.C.STATE, self.C.MIRROR, self.Q.mode = self.o

    def req(self, row=2244, by="cap", key=None, **pl):
        p = dict(branch=BR, head=H1, tests="pass", waiting_on=""); p.update(pl)
        return self.Q.validate(self.Q.request("ledger.report", "plan", row, p, by, "builder report", key))

    def go(self, kv, req, dry=False):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, dry, opener=opener, log_path=self.log, now=NOW))

    def handle(self, js, kv, req):
        async def opener(): return kv, kv
        m = Msg(req); asyncio.run(self.C.handle(js, m, dict(attempts={}, hold_until=0, hold_why=""), opener, self.log, lambda *a, **k: (404, {}), None)); return m

    def log_lines(self):
        return open(self.log).read().splitlines() if os.path.exists(self.log) else []

    # AP1
    def test_report_is_the_seventh_ledger_op_and_listed_in_ops(self):
        Q = self.Q
        self.assertEqual((Q.LEDGER_OPS[-1], len(Q.LEDGER_OPS)), ("ledger.report", 10))   # the ticket said the 7th of 7: rows 2263 and 2264 added 3 ops since
        self.assertEqual((Q.OPS.count("ledger.report"), len(Q.OPS)), (1, 68))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf): asyncio.run(self.CLI.go(["ops"]))
        self.assertEqual(buf.getvalue().count("ledger.report"), 1)
        seen = []
        def fake(op, repo, target, payload, by, reason, key, **kw): seen.append((op, repo, target, payload, by)); raise RuntimeError("stop before the queue")
        real, self.CLI.Q.request = self.CLI.Q.request, fake
        async def no_connect(*a, **k): return types.SimpleNamespace(close=lambda: asyncio.sleep(0), drain=lambda: asyncio.sleep(0)), None   # go() connects before it builds a request: no NATS here
        realc, self.CLI.Q.connect = self.CLI.Q.connect, no_connect
        try:
            with self.assertRaises(RuntimeError): asyncio.run(self.CLI.go(["ledger", "report", "2244", "--branch", BR, "--head", H1, "--tests", "fail", "--waiting-on", "Cap", "--by", "parker"]))
        finally:
            self.CLI.Q.request, self.CLI.Q.connect = real, realc
        self.assertEqual(seen, [("ledger.report", "plan", "2244", dict(branch=BR, head=H1, tests="fail", waiting_on="Cap"), "parker")])


    # AP1, named as DoD-1 of row 2275 names it: the same assertions as the seventh-named test above (kept, an old test id must not go)
    def test_report_is_the_tenth_ledger_op_and_listed_in_ops(self):
        self.test_report_is_the_seventh_ledger_op_and_listed_in_ops()
    # AP2
    def test_bad_report_requests_are_refused_with_no_write(self):
        Q = self.Q; kv = CKV({2244: ROW(stage=3)})
        self.req()   # a good request validates
        bad = [("head", dict(head="A" * 40)), ("head", dict(head="a" * 39)), ("tests", dict(tests="passed")), ("branch", dict(branch="")), ("branch", dict(branch="../x")), ("branch", dict(branch="b" * 201)),
               ("waiting_on", dict(waiting_on="w" * 121)), ("waiting_on", dict(waiting_on="--x"))]
        for field, pl in bad:
            with self.assertRaises(Q.Invalid, msg=str(pl)) as cm: self.req(**pl)
            self.assertIn(field, str(cm.exception))
        with self.assertRaises(Q.Invalid) as cm: Q.validate(Q.request("ledger.report", "code", 2244, dict(branch=BR, head=H1, tests="pass", waiting_on=""), "cap", "r"))
        self.assertIn("clark-plan", str(cm.exception))
        with self.assertRaises(Q.Invalid) as cm: self.req(row="abc")
        self.assertIn("target", str(cm.exception))
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.report", "plan", 2244, dict(branch=BR, head=H1, tests="pass", waiting_on="", stage=3), "cap", "r"))   # no stage field
        self.assertEqual(kv.writes, 0)

    # AP3
    def test_report_writes_entry_head_in_one_guarded_write(self):
        kv = CKV({2244: ROW(stage=3)}); req = self.req(key="rep-key-0123456789abcdef"); res = self.go(kv, req)
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)
        d = kv.row(2244); self.assertEqual((d["entry_head"], d["stage"]), (H1, 3))
        last = d["fix_log"][-1]; self.assertEqual((last["cmd"], last["by"]), ("report", "cap")); self.assertIn("[dume " + req["key"][:12] + "]", last["reason"])
        lines = self.log_lines(); self.assertEqual(len(lines), 1, lines); self.assertIn("cap", lines[0])

    # AP4 tower half
    def test_tests_result_lands_in_gate_results_three_cases(self):
        other = dict(result="pass", at=5, basis="x")
        for tests in ("pass", "fail", "not_checked"):
            kv = CKV({2244: ROW(stage=3, gate_results=dict(lint=other))}); res = self.go(kv, self.req(tests=tests, waiting_on="Cap read" if tests != "not_checked" else ""))
            self.assertEqual(res["status"], "done", res); g = kv.row(2244)["gate_results"]
            self.assertEqual((g["builder_tests"]["result"], g["builder_tests"]["at"]), (tests, NOW)); self.assertEqual(g["lint"], other)
            if tests == "not_checked": self.assertEqual(g["builder_tests"]["basis"], "not checked: the builder did not report a test result")
            else: self.assertEqual(g["builder_tests"]["basis"], "builder run on branch %s head %s; waiting on: Cap read" % (BR, H1[:8]))
        kv = CKV({2244: ROW(stage=3)}); self.go(kv, self.req()); self.assertEqual(kv.row(2244)["gate_results"]["builder_tests"]["basis"], "builder run on branch %s head %s" % (BR, H1[:8]))

    # AP5
    def test_stage_rule_two_to_three_only_and_refusals_write_nothing(self):
        kv = CKV({2244: ROW(stage=2)}); res = self.go(kv, self.req()); d = kv.row(2244)
        self.assertEqual((res["status"], kv.writes, d["stage"]), ("done", 1, 3)); self.assertIn("reported by cap", d["src"])
        kv = CKV({2244: ROW(stage=4)}); res = self.go(kv, self.req()); self.assertEqual((res["status"], kv.writes, kv.row(2244)["stage"]), ("done", 1, 4))
        kv = CKV({2244: ROW(stage=2, stage_numbering=2)}); res = self.go(kv, self.req()); self.assertEqual((res["status"], kv.row(2244)["stage"]), ("done", 3))   # numbering 2: the same 2 -> 3
        for name, row, want in (("stage 1", ROW(stage=1), "stage 1"), ("pinned", ROW(stage=2, pin=dict(stage=2, by="jarvis", ts=1, reason="r")), "pinned"), ("numbering 7", ROW(stage=2, stage_numbering=7), "stage_numbering")):
            kv = CKV({2244: row}); res = self.go(kv, self.req()); self.assertEqual((res["status"], kv.writes), ("failed", 0), name); self.assertIn(want, res["detail"]["error"], name)
        kv = CKV({2244: ROW(stage=3)}); res = self.go(kv, self.req(row=999)); self.assertEqual((res["status"], kv.writes), ("failed", 0)); self.assertIn("not in the ledger", res["detail"]["error"])

    # AP6
    def test_same_key_once_new_key_same_values_is_noop_and_conflict_retries(self):
        js = JS(self.Q); kv = CKV({2244: ROW(stage=3)}); req = self.req(key="same-key-000000000001")   # case 1: the same key twice through the consumer: 1 result, 1 write
        m1 = self.handle(js, kv, req); m2 = self.handle(js, kv, req)
        self.assertTrue(m1.acked and m2.acked); self.assertEqual(kv.writes, 1); self.assertEqual(js.hist.count((req["key"], "done")), 1); self.assertEqual(len(kv.row(2244)["fix_log"]), 1)
        res = self.go(kv, self.req(key="new-key-0000000000002"))   # case 2: a new key, the same values
        self.assertEqual((res["status"], kv.writes), ("noop", 1), res); self.assertIn("already has entry_head %s" % H1, res["detail"]["output"])
        kv2 = CKV({2244: ROW(stage=3)}); kv2.always_conflict = True   # case 3: a compare-and-set conflict is a retry on the same key
        with self.assertRaises(self.C.Transient): self.go(kv2, self.req(key="conflict-key-00000003"))
        self.assertEqual(kv2.writes, 0)
        kv3 = CKV({2244: ROW(stage=3)}); self.go(kv3, self.req(tests="fail", key="k4a-00000000000000")); self.assertEqual(kv3.writes, 1)   # case 4: the same head with another tests value is applied
        res = self.go(kv3, self.req(tests="pass", key="k4b-00000000000000")); d = kv3.row(2244)
        self.assertEqual((res["status"], kv3.writes, d["gate_results"]["builder_tests"]["result"], d["entry_head"], d["stage"]), ("done", 2, "pass", H1, 3), res)

    # AP7
    def test_allow_list_gates_the_report_op_on_a_tmp_file(self):
        Q = self.Q; team = Q.TEAM; self.assertEqual(len(team), 11); self.assertEqual(Q.ALLOW_DEFAULT["ledger.report"], team)   # default: all 11
        path = os.path.join(self.tmp, "tmp-allow.json"); six = ["cap", "banner", "stark", "parker", "hill", "tower"]
        with open(path, "w") as f: json.dump({"ledger.report": six}, f)
        self.assertEqual(sorted(n for n in team if Q.allowed("ledger.report", n, path)), sorted(six))
        self.assertEqual(sorted(n for n in team if not Q.allowed("ledger.report", n, path)), ["friday", "jarvis", "lang", "romanoff", "wanda"])
        self.assertIn("is not on the allow list for ledger.report", Q.allow_reason("ledger.report", "wanda", path))
        live = json.load(open(os.path.join(self.tmp, "state", "dume-allow.json"))); self.assertEqual(live["ledger.report"], six)   # the patched live entry is the same six
        kv = CKV({2244: ROW(stage=3)}); self.assertEqual(kv.writes, 0)


if __name__ == "__main__":
    unittest.main()
