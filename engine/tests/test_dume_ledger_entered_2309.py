"""Row 2309 (tower half): Dum-E queue op `ledger.entered`, a NARROW op that sets the row field `entered` and nothing else.
Payload exactly {entered, if_rev}; the handler (ledger_cmds.run via execute_ledger) writes only when the row has no valid `entered` AND its revision still equals if_rev; stage, sub_state and every other field stay.
Base: the pinned copies of the tower files of 12-10 (tower-patch/fixtures, from comms/2275-live-copy: dume_queue 86e67583, dume_consumer becc9140, ledger_cmds 41177b83, dume-allow 680bbc48), then tower-patch/dume_ledger_entered.patch applied to a temp copy with `patch -p1` (no fuzz, no offset).
Fake KV, no NATS, no GitHub, the queue state directory points at the temp copy. A missing `patch` program is an error, never a skip."""
import asyncio, hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, types, unittest

from test_ledger_setpr import BASE, KV, MODS, NOW, rd_b
from test_ledger_report import JS, Msg

HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
PATCH = os.path.join(TP, "dume_ledger_entered.patch")
BASE2 = dict(BASE)
BASE2.update({
    "dume_queue.py": (os.path.join(FX, "dume_queue.live-86e67583.py"), "86e67583d73a5a19"),
    "dume_consumer.py": (os.path.join(FX, "dume_consumer.live-becc9140.py"), "becc9140e96d73d5"),
    "ledger_cmds.py": (os.path.join(FX, "ledger_cmds.live-41177b83.py"), "41177b83e916c1f4"),
    "state/dume-allow.json": (os.path.join(FX, "dume-allow.live-680bbc48.json"), "680bbc48fc8d28fa"),
})
T = NOW - 3600   # an event time
CORRECT_ALLOW = ["cap", "banner", "stark", "lang", "wanda", "romanoff", "friday", "jarvis", "hill", "parker", "tower", "creaite-guard"]


def ROW2(n=2244, **k):
    d = dict(row=n, stage=2, stage_numbering=2, release="1.6", owner="parker", pr=None, hold="", sub_state="build", gh_state={}); d.update(k); return d


class Entered(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = {m: sys.modules.get(m) for m in MODS}; c.path = list(sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (src, sha) in BASE2.items():
            assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
            shutil.copy(src, os.path.join(c.tmp, name))
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=c.tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, PATCH + "\n" + r.stdout + r.stderr
        for m in MODS: sys.modules.pop(m, None)
        sys.path.insert(0, c.tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.L = importlib.import_module("ledger_cmds"); c.G = importlib.import_module("ledger_guard")

    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path
        for m in MODS:
            sys.modules.pop(m, None)
            if c.saved[m] is not None: sys.modules[m] = c.saved[m]
        shutil.rmtree(c.tmp, ignore_errors=True)

    def setUp(self):
        self.log = os.path.join(self.tmp, "fixes-%s.log" % self.id().split(".")[-1])
        C, Q = self.C, self.Q; self.o = (C.AUDIT, C.LOGF, C.STATE, C.MIRROR, Q.mode, Q.ST, Q.time)
        C.AUDIT, C.LOGF, C.STATE, C.MIRROR = self.log + ".audit", self.log + ".log", self.log + ".state", self.log + ".mirror"; Q.mode = lambda: "live"; Q.ST = os.path.join(self.tmp, "state")
        Q.time = types.SimpleNamespace(time=lambda: NOW)   # the +60 bound reads this clock, never the wall clock
    def tearDown(self): self.C.AUDIT, self.C.LOGF, self.C.STATE, self.C.MIRROR, self.Q.mode, self.Q.ST, self.Q.time = self.o

    def req(self, row=2244, by="parker", key=None, reason="entered backfill from the stage event", **pl):
        p = dict(entered=T, if_rev=1); p.update(pl)
        return self.Q.validate(self.Q.request("ledger.entered", "plan", row, p, by, reason, key or "tick-entered_backfill-%s-%s" % (row, p.get("if_rev") if isinstance(p.get("if_rev"), int) else 0)))

    def go(self, kv, req, dry=False):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, dry, opener=opener, log_path=self.log, now=NOW))

    def handle(self, js, kv, req):
        async def opener(): return kv, kv
        m = Msg(req); asyncio.run(self.C.handle(js, m, dict(attempts={}, hold_until=0, hold_why=""), opener, self.log, lambda *a, **k: (404, {}), None)); return m

    # validation
    def test_ledger_entered_is_a_listed_ledger_op(self):
        Q = self.Q; self.assertEqual((Q.LEDGER_OPS[-1], Q.OPS.count("ledger.entered"), Q.LEDGER_OPS.count("ledger.entered")), ("ledger.entered", 1, 1))

    def test_bad_payload_shapes_are_refused(self):
        Q = self.Q
        for bad in (dict(entered=True), dict(entered=1.5), dict(entered="7"), dict(entered=-1), dict(entered=None), dict(entered=NOW + 61), dict(entered=10 ** 12),
                    dict(if_rev=True), dict(if_rev=1.0), dict(if_rev="1"), dict(if_rev=-1), dict(if_rev=None), dict(stage=3), dict(sub_state="qa"), dict(fields={})):
            with self.assertRaises(Q.Invalid, msg=str(bad)): self.req(**bad)
        for missing in ("entered", "if_rev"):
            p = dict(entered=T, if_rev=1); del p[missing]
            with self.assertRaises(Q.Invalid, msg=missing): Q.validate(Q.request("ledger.entered", "plan", 2244, p, "parker", "why", "k-%s" % missing))
        for r in ("", "   ", "a\nb"):
            with self.assertRaises(Q.Invalid, msg=repr(r)): self.req(reason=r)
        for row in ("0", "x", "12a", ""):
            with self.assertRaises(Q.Invalid, msg=row): self.req(row=row)
        self.req(entered=0); self.req(entered=NOW + 60); self.req(entered=NOW)

    def test_the_allow_list_mirrors_ledger_correct(self):
        Q = self.Q; live = json.load(open(os.path.join(self.tmp, "state", "dume-allow.json")))
        self.assertEqual(live["ledger.entered"], CORRECT_ALLOW); self.assertEqual(live["ledger.entered"], live["ledger.correct"])
        for who in CORRECT_ALLOW: self.assertTrue(Q.allowed("ledger.entered", who), who)
        for who in ("feed-intake", "nobody", ""): self.assertFalse(Q.allowed("ledger.entered", who), who)
        self.assertIn("is not on the allow list for ledger.entered", Q.allow_reason("ledger.entered", "feed-intake"))
        self.assertEqual(Q.ALLOW_DEFAULT["ledger.correct"], Q.TEAM)

    # handler
    def test_the_handler_sets_entered_only_and_through_the_guard(self):
        G = self.G; kv = KV({2244: ROW2()}); calls = []; real = G.write
        async def spy(b, key, new, **kw): calls.append((str(key), kw.get("cmd"), kw.get("by"))); return await real(b, key, new, **kw)
        G.write = spy
        try: res = self.go(kv, self.req())
        finally: G.write = real
        self.assertEqual((res["status"], kv.writes), ("done", 1), res); self.assertEqual(calls, [("2244", "entered", "parker")])
        d, before = kv.row(2244), ROW2()
        self.assertEqual(d["entered"], T)
        for k, v in before.items(): self.assertEqual(d[k], v, k)   # stage, sub_state, release, owner, pr ... untouched
        self.assertEqual(d["fix_log"][-1]["cmd"], "entered"); self.assertEqual(d["fix_log"][-1]["new"], {"entered": T})

    def test_a_dry_run_writes_nothing(self):
        kv = KV({2244: ROW2()}); res = self.go(kv, self.req(), dry=True)
        self.assertEqual((res["status"], kv.writes), ("dry_run", 0), res); self.assertNotIn("entered", kv.row(2244))

    def test_a_stale_revision_is_refused_and_nothing_is_written(self):
        kv = KV({2244: ROW2()}); asyncio.run(kv.update("2244", json.dumps(dict(ROW2(), hold="x")).encode(), last=1)); w = kv.writes   # someone wrote: revision 2
        res = self.go(kv, self.req(if_rev=1))
        self.assertEqual((res["status"], kv.writes), ("failed", w), res); self.assertIn("changed since the read", res["detail"]["error"]); self.assertNotIn("entered", kv.row(2244))

    def test_a_row_with_a_valid_entered_is_untouched(self):
        kv = KV({2244: ROW2(entered=T - 500)}); res = self.go(kv, self.req())
        self.assertEqual((res["status"], kv.writes, kv.row(2244)["entered"]), ("noop", 0, T - 500), res)

    def test_a_bad_existing_entered_is_replaced(self):
        for bad in (True, "7", 1.5, -3, NOW + 5000, None):
            kv = KV({2244: ROW2(entered=bad)}); res = self.go(kv, self.req())
            self.assertEqual((res["status"], kv.writes, kv.row(2244)["entered"]), ("done", 1, T), (bad, res))

    def test_a_second_apply_writes_nothing(self):
        kv = KV({2244: ROW2()}); r1 = self.go(kv, self.req(if_rev=1)); r2 = self.go(kv, self.req(if_rev=2, key="tick-entered_backfill-2244-2"))
        self.assertEqual((r1["status"], r2["status"], kv.writes), ("done", "noop", 1), (r1, r2)); self.assertEqual(kv.row(2244)["entered"], T)

    def test_the_same_key_twice_writes_once(self):
        js = JS(self.Q); kv = KV({2244: ROW2()}); req = self.req(key="tick-entered_backfill-2244-1")
        m1 = self.handle(js, kv, req); m2 = self.handle(js, kv, req)
        self.assertTrue(m1.acked and m2.acked); self.assertEqual(kv.writes, 1)

    def test_a_missing_row_is_refused(self):
        kv = KV({}); res = self.go(kv, self.req()); self.assertEqual((res["status"], kv.writes), ("failed", 0), res)


if __name__ == "__main__":
    unittest.main()
