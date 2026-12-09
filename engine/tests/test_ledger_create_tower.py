"""Row 2261 (tower half, AP1; the bifrost side is test_ledger_create.py): Dum-E queue op `ledger.create ROW --title --src --by --key`. It writes ONE stage 0 row (row, stage 0, stage_numbering 2, title, release "", owner "", pr None, hold "", src, by, ts, entered)
only through ledger_guard.write(mode="create"); the same key twice writes once; an existing row is refused by name and not changed; a ROW that is not a whole number from 1 to 999999 is refused; the allow list
holds ledger.create for the requester feed-intake only. NOT in this file: AP2 to AP6 (intake switch, config entry, --replay, the 37-issue back-fill, verify): they are the repo half (tools/feed_events.py, engine/bifrost/kv_intake.py).
Base: the pinned live tower files (tower-patch/fixtures), the patches of rows 2263, 2264, 2286 and 2275, then tower-patch/dume_ledger_create.patch, applied to a temp copy with `patch -p1` (no fuzz, no offset).
Fake KV, a fake JetStream, no NATS, no GitHub, the state directory of the queue module points at the temp copy (never the live ~/wo/state). A missing `patch` program is an error, never a skip."""
import asyncio, contextlib, hashlib, importlib, io, json, os, shutil, subprocess, sys, tempfile, types, unittest

from test_ledger_setpr import BASE, KV, MODS, NOW, rd_b
from test_ledger_report import JS, Msg

HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch")
PATCHES = [os.path.join(TP, n) for n in ("dume_ledger_remove_dispose.patch", "dume_ledger_setpr.patch", "dume_ledger_setpr_replace_merged.patch", "dume_ledger_report.patch", "dume_ledger_create.patch")]
MODS2 = MODS + ("dume_cli",)
TITLE, SRC = "Bifrost Defect: intake test ticket", "intake: new issue 2300 of clark-plan"
TS = NOW - 5   # the event time travels in the payload (row 2261 R4): ts and entered of the row


class CKV(KV):
    """KV with create (NATS KV create fails when the key exists), a switch for a create that stores other bytes, and a switch that makes get fail"""
    store_other = False; fail_get = False; creates = 0
    async def get(self, k):
        if self.fail_get and self.creates: raise OSError("nats down")
        return await super().get(k)
    async def create(self, k, data):
        if k in self.rows: raise RuntimeError("wrong last sequence")
        self.creates += 1; self.rows[k] = ((b"{}" if self.store_other else data) if isinstance(data, bytes) else data.encode(), 1); self.writes += 1; return 1


class Create(unittest.TestCase):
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
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.L = importlib.import_module("ledger_cmds"); c.G = importlib.import_module("ledger_guard"); c.CLI = importlib.import_module("dume_cli")

    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path
        for m in MODS2:
            sys.modules.pop(m, None)
            if c.saved[m] is not None: sys.modules[m] = c.saved[m]
        shutil.rmtree(c.tmp, ignore_errors=True)

    def setUp(self):
        self.log = os.path.join(self.tmp, "fixes-%s.log" % self.id().split(".")[-1])
        C, Q = self.C, self.Q; self.o = (C.AUDIT, C.LOGF, C.STATE, C.MIRROR, Q.mode, Q.ST)
        C.AUDIT, C.LOGF, C.STATE, C.MIRROR = self.log + ".audit", self.log + ".log", self.log + ".state", self.log + ".mirror"; Q.mode = lambda: "live"; Q.ST = os.path.join(self.tmp, "state")
    def tearDown(self): self.C.AUDIT, self.C.LOGF, self.C.STATE, self.C.MIRROR, self.Q.mode, self.Q.ST = self.o

    def req(self, row=2300, by="feed-intake", key=None, **pl):
        p = dict(title=TITLE, src=SRC, by=by, ts=TS); p.update(pl)   # the payload the intake client sends: kv_intake.create_via_dume
        return self.Q.validate(self.Q.request("ledger.create", "plan", row, p, by, "intake", key))

    def go(self, kv, req, dry=False):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, dry, opener=opener, log_path=self.log, now=NOW))

    def handle(self, js, kv, req):
        async def opener(): return kv, kv
        m = Msg(req); asyncio.run(self.C.handle(js, m, dict(attempts={}, hold_until=0, hold_why=""), opener, self.log, lambda *a, **k: (404, {}), None)); return m

    # AP1
    def test_ledger_create_writes_one_stage_0_row_only_through_the_guard(self):
        Q, G = self.Q, self.G; self.assertEqual((Q.LEDGER_OPS[-1], Q.OPS.count("ledger.create")), ("ledger.create", 1))
        kv = CKV({}); calls = []; real = G.write
        async def spy(b, key, new, **kw): calls.append((str(key), kw.get("mode"), kw.get("by"), kw.get("cmd"))); return await real(b, key, new, **kw)
        G.write = spy
        try: res = self.go(kv, self.req())
        finally: G.write = real
        self.assertEqual((res["status"], kv.writes, kv.creates), ("done", 1, 1), res)
        self.assertEqual(calls, [("2300", "create", "feed-intake", "create")])   # the one write went through ledger_guard.write(mode="create")
        d = kv.row(2300)
        self.assertEqual(d, dict(row=2300, stage=0, stage_numbering=2, title=TITLE, release="", owner="", pr=None, hold="", src=SRC, by="feed-intake", ts=TS, entered=TS))
        lines = open(self.log).read().splitlines(); self.assertEqual(len(lines), 1, lines); self.assertIn("feed-intake", lines[0])

    def test_the_same_key_twice_writes_once(self):
        js = JS(self.Q); kv = CKV({}); req = self.req(key="create-key-0000000001")
        m1 = self.handle(js, kv, req); m2 = self.handle(js, kv, req)
        self.assertTrue(m1.acked and m2.acked); self.assertEqual((kv.writes, kv.creates), (1, 1)); self.assertEqual(js.hist.count((req["key"], "done")), 1)

    def test_an_existing_row_is_refused_by_name_and_not_changed(self):
        before = dict(row=2300, stage=3, title="OLD", src="old", by="cap", ts=1, entered=1, release="1.6", owner="cap", pr=7, hold="")
        kv = CKV({2300: before}); res = self.go(kv, self.req(key="create-key-0000000002"))
        self.assertEqual((res["status"], kv.writes, kv.creates), ("noop", 0, 0), res); self.assertIn("row 2300 already exists: not created, not changed", res["detail"]["output"])   # noop: intake reads it as "exists" (kv_intake.create_via_dume); self.assertEqual(kv.row(2300), before)

    def test_a_row_number_that_is_not_1_to_999999_is_refused(self):
        Q = self.Q
        for bad in ("0", "-5", "12a", "1000000", "", "007"):
            with self.assertRaises(Q.Invalid, msg=bad) as cm: self.req(row=bad)
            self.assertIn("target", str(cm.exception), bad)
        for good in ("1", "999999", "2300"): self.req(row=good)
        for row in (0, -5, "12a"):   # the command itself refuses too (it is run by the consumer and by the CLI on the tower)
            out = []; self.assertEqual(asyncio.run(self.L.run("create", [str(row), "--title", "t", "--src", "s", "--by", "feed-intake", "--apply"], opener=None, out=out.append, log_path=self.log, now=NOW)), 1, row); self.assertIn("REFUSED", out[0])

    def test_the_allow_list_holds_ledger_create_for_feed_intake_only(self):
        Q = self.Q; live = json.load(open(os.path.join(self.tmp, "state", "dume-allow.json"))); self.assertEqual(live["ledger.create"], ["feed-intake"])
        self.assertEqual(Q.ALLOW_DEFAULT["ledger.create"], ("feed-intake",))
        self.assertTrue(Q.allowed("ledger.create", "feed-intake")); self.assertIn("is not on the allow list for ledger.create", Q.allow_reason("ledger.create", "wanda"))
        for who in Q.TEAM:
            with self.assertRaises(Q.Invalid, msg=who): self.req(by=who)
        self.assertEqual(sum(1 for k, v in live.items() if k == "ledger.create"), 1)
        self.assertEqual(Q.ALLOW_DEFAULT["ledger.setpr"], Q.TEAM)   # no other op changed

    def test_a_dry_run_writes_nothing_and_a_bad_title_or_src_is_refused(self):
        kv = CKV({}); res = self.go(kv, self.req(), dry=True); self.assertEqual((res["status"], kv.writes), ("dry_run", 0), res); self.assertIn("DRY RUN row 2300 create", " ".join(res["detail"]["would"]))
        Q = self.Q
        for field, pl in (("title", dict(title="")), ("title", dict(title="x" * 301)), ("title", dict(title="a\nb")), ("title", dict(title="--x")), ("src", dict(src="")), ("src", dict(src="s" * 201)), ("src", dict(src="--s"))):
            with self.assertRaises(Q.Invalid, msg=str(pl)) as cm: self.req(**pl)
            self.assertIn(field, str(cm.exception))
        for extra in (dict(stage=1), dict(owner="cap"), dict(release="1.6"), dict(by="cap"), dict(ts="5"), dict(ts=True), dict(ts=0)):   # no stage, owner or release field; by must be the requester; ts a whole number
            with self.assertRaises(Q.Invalid, msg=str(extra)): self.req(**extra)
        self.req(by="feed-intake"); Q.validate(Q.request("ledger.create", "plan", 2300, dict(title=TITLE, src=SRC), "feed-intake", "r"))   # by and ts are optional
        with self.assertRaises(Q.Invalid): Q.validate(Q.request("ledger.create", "code", 2300, dict(title=TITLE, src=SRC), "feed-intake", "r"))   # repo clark-plan only

    def test_a_row_that_cannot_be_read_back_is_not_checked_never_done(self):
        kv = CKV({}); kv.store_other = True
        with self.assertRaises(self.C.Transient) as cm: self.go(kv, self.req(key="create-key-0000000003"))
        self.assertIn("NOT CHECKED", str(cm.exception))
        kv = CKV({}); kv.fail_get = True
        with self.assertRaises(self.C.Transient) as cm: self.go(kv, self.req(key="create-key-0000000004"))
        self.assertIn("NOT CHECKED", str(cm.exception))

    def test_the_client_builds_the_op_with_title_and_src(self):
        seen = []
        def fake(op, repo, target, payload, by, reason, key, **kw): seen.append((op, repo, target, payload, by)); raise RuntimeError("stop before the queue")
        async def no_connect(*a, **k): return types.SimpleNamespace(close=lambda: asyncio.sleep(0), drain=lambda: asyncio.sleep(0)), None
        real, realc = self.CLI.Q.request, self.CLI.Q.connect; self.CLI.Q.request, self.CLI.Q.connect = fake, no_connect
        try:
            with self.assertRaises(RuntimeError): asyncio.run(self.CLI.go(["ledger", "create", "2300", "--title", TITLE, "--src", SRC, "--by", "feed-intake"]))
        finally: self.CLI.Q.request, self.CLI.Q.connect = real, realc
        self.assertEqual(seen, [("ledger.create", "plan", "2300", dict(title=TITLE, src=SRC, by="feed-intake"), "feed-intake")])


if __name__ == "__main__":
    unittest.main()
