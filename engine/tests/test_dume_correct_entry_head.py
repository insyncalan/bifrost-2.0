"""Bifrost Defect: the move to Build never recorded entry_head. kv_ledger.move sends fields={"entry_head": sha} in the ledger.correct payload (tools/pickup_path.py kv_run), but the live Dum-E consumer ran
`ledger_cmds correct ROW STAGE` and dropped payload.fields (dume_consumer.execute_ledger, the "correct" branch), so a row at stage 2 had no entry_head and pickup said "NOT CHECKED: the KV row has no entry_head".
Base: the pinned live tower files of 17-12 (tower-patch/fixtures: dume_queue fddb996e, dume_consumer 91199b08, ledger_cmds 4a8c70a0, ledger_guard 961cb75b, ledger fd9dd9e3, allow b44e2e3a),
then tower-patch/dume_correct_entry_head.patch on a temp copy with `patch -p1` (no fuzz, no offset). The same request is run on the UNPATCHED copy to show it fails before. Fake KV, no NATS, no GitHub. A missing `patch` program is an error."""
import asyncio, hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, types, unittest

from test_ledger_setpr import KV, MODS, NOW, rd_b

HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
PATCH = os.path.join(TP, "dume_correct_entry_head.patch")
PATCH2 = os.path.join(TP, "dume_correct_fields_allow.patch")   # applied second, on the tower state after the first (the tower is already patched with the first)
BASE = {
    "dume_queue.py": (os.path.join(FX, "dume_queue.live-fddb996e.py"), "fddb996e2633a6ef"),
    "dume_consumer.py": (os.path.join(FX, "dume_consumer.live-91199b08.py"), "91199b08e2ada0df"),
    "ledger_cmds.py": (os.path.join(FX, "ledger_cmds.live-4a8c70a0.py"), "4a8c70a03dbdc84c"),
    "ledger_guard.py": (os.path.join(FX, "ledger_guard.live-961cb75b.py"), "961cb75b8ec8cf0c"),
    "ledger.py": (os.path.join(FX, "ledger.live-fd9dd9e3.py"), "fd9dd9e3"),
    "ledger_remove.py": (os.path.join(FX, "ledger_remove.live-f9b19e5c.py"), "f9b19e5c6849ea76"),
    "ledger_pr_read.py": (os.path.join(FX, "ledger_pr_read.live-ee54671c.py"), "ee54671c"),
    "state/dume-allow.json": (os.path.join(FX, "dume-allow.live-b44e2e3a.json"), "b44e2e3a"),
}
SHA = "cda0b2f7" + "0" * 32
ROW1 = dict(row=2376, stage=1, stage_numbering=2, release="", owner="parker", pr=None, hold="", gh_state={}, ready_hash="h")


def load(tmp, patched):
    os.makedirs(os.path.join(tmp, "state"))
    for name, (src, sha) in BASE.items():
        assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
        shutil.copy(src, os.path.join(tmp, name))
    if patched:
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tmp, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        if patched == 2:
            r = subprocess.run(["patch", "-p1", "-i", PATCH2], cwd=tmp, capture_output=True, text=True)
            assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
    for m in MODS: sys.modules.pop(m, None)
    sys.path.insert(0, tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
    return importlib.import_module("dume_queue"), importlib.import_module("dume_consumer")


class Base(unittest.TestCase):
    patched = 1

    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.saved = {m: sys.modules.get(m) for m in MODS}; self.path = list(sys.path)
        self.Q, self.C = load(self.tmp, self.patched)
        self.log = os.path.join(self.tmp, "fixes.log"); C, Q = self.C, self.Q
        C.AUDIT, C.LOGF, C.STATE, C.MIRROR = self.log + ".audit", self.log + ".log", self.log + ".state", self.log + ".mirror"
        Q.mode = lambda: "live"; Q.ST = os.path.join(self.tmp, "state"); Q.time = types.SimpleNamespace(time=lambda: NOW)

    def tearDown(self):
        sys.path[:] = self.path
        for m in MODS:
            sys.modules.pop(m, None)
            if self.saved[m] is not None: sys.modules[m] = self.saved[m]
        shutil.rmtree(self.tmp, ignore_errors=True)

    def req(self, stage=2, fields=None, key="tick-pickup-path-2376-1"):
        p = dict(stage=stage, sub_state=None, fields=fields, if_rev=1)
        return self.Q.validate(self.Q.request("ledger.correct", "plan", 2376, p, "tower", "Alan words: pickup", key))

    def go(self, kv, req):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, False, opener=opener, log_path=self.log, now=NOW))


class Before(Base):
    patched = 0

    def test_unpatched_dume_drops_the_entry_head(self):   # the defect: done, stage 2, but no entry_head on the row
        kv = KV({2376: ROW1}); res = self.go(kv, self.req(fields={"entry_head": SHA}))
        self.assertEqual(res["status"], "done"); self.assertEqual(kv.row(2376)["stage"], 2); self.assertNotIn("entry_head", kv.row(2376))


class After(Base):
    patched = 2   # both patches: the state the tower will have
    def test_the_move_to_build_records_entry_head_in_the_same_write(self):
        kv = KV({2376: ROW1}); res = self.go(kv, self.req(fields={"entry_head": SHA}))
        self.assertEqual((res["status"], kv.writes), ("done", 1), res); d = kv.row(2376)
        self.assertEqual((d["stage"], d["entry_head"]), (2, SHA)); self.assertEqual(d["fix_log"][-1]["new"], {"stage": 2, "entry_head": SHA})

    def test_a_move_without_fields_is_as_before(self):
        kv = KV({2376: ROW1}); res = self.go(kv, self.req()); self.assertEqual(res["status"], "done"); self.assertNotIn("entry_head", kv.row(2376))

    def test_bad_fields_are_refused(self):
        Q = self.Q
        for bad in ({"entry_head": "abc"}, {"entry_head": SHA.upper()}, {"entry_head": None}):   # changed 17-12 (fields_allow): {entry_head, entered}, {entered}, {} and "x" were refused by the first patch and are now accepted, see AfterFieldsAllow
            with self.assertRaises(Q.Invalid, msg=str(bad)): self.req(fields=bad)
        with self.assertRaises(Q.Invalid): self.req(stage=3, fields={"entry_head": SHA})

    def test_the_cli_refuses_a_bad_sha_and_a_stage_other_than_2(self):
        L = importlib.import_module("ledger_cmds"); kv = KV({2376: ROW1})
        async def opener(): return kv, kv
        for a in (["2376", "3", "--entry-head", SHA], ["2376", "2", "--entry-head", "zz"]):
            out = []; rc = asyncio.run(L.run("correct", a + ["--by", "tower", "--reason", "r", "--apply"], opener=opener, out=out.append, log_path=self.log, now=NOW))
            self.assertEqual((rc, kv.writes), (1, 0), out)


class AfterFieldsAllow(Base):
    """tower-patch/dume_correct_fields_allow.patch on top of the entry_head patch: entry_head is still strict, every other key is as before 17-12 (not refused)."""
    patched = 2

    def test_entry_head_alone_ok(self):
        kv = KV({2376: ROW1}); res = self.go(kv, self.req(fields={"entry_head": SHA})); self.assertEqual(res["status"], "done"); self.assertEqual(kv.row(2376)["entry_head"], SHA)

    def test_entry_head_with_entered_ok(self):
        kv = KV({2376: ROW1}); res = self.go(kv, self.req(fields={"entry_head": SHA, "entered": 1700000000})); self.assertEqual(res["status"], "done"); self.assertEqual(kv.row(2376)["entry_head"], SHA)

    def test_entered_alone_and_other_keys_ok_on_any_stage(self):
        for stage, f in ((2, {"entered": 5}), (3, {"qa_assignee": "hawkeye"}), (2, {"qa_assignee": "hawkeye"}), (4, {"rework": True}), (1, {"stopped": True}), (2, {}), (2, {"made_up_key": 1})):
            self.req(stage=stage, fields=f)   # validate does not raise; the consumer drops every key but entry_head as it did before 17-12

    def test_entry_head_bad_sha_refused(self):
        for bad in ("abc", SHA.upper(), SHA[:-1], None, ""):
            with self.assertRaises(self.Q.Invalid, msg=str(bad)): self.req(fields={"entry_head": bad})
            with self.assertRaises(self.Q.Invalid, msg=str(bad)): self.req(fields={"entry_head": bad, "entered": 5})

    def test_entry_head_off_stage_2_refused(self):
        for stage in (0, 1, 3, 8):
            with self.assertRaises(self.Q.Invalid): self.req(stage=stage, fields={"entry_head": SHA})
            with self.assertRaises(self.Q.Invalid): self.req(stage=stage, fields={"entry_head": SHA, "qa_assignee": "x"})

    def test_a_stage_3_move_with_qa_assignee_runs(self):
        kv = KV({2376: dict(ROW1, stage=2)}); res = self.go(kv, self.req(stage=3, fields={"qa_assignee": "hawkeye"})); self.assertEqual(res["status"], "done"); self.assertEqual(kv.row(2376)["stage"], 3)


if __name__ == "__main__":
    unittest.main()
