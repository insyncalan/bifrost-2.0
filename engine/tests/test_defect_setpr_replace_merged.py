"""Row 2286: Dum-E `ledger.setpr` can carry one optional flag, replace_merged, so a row that has a merged PR takes its last merged PR (row 1203: first PR
-> clark #2751). Default unchanged (first PR only). Base: the pinned live tower files (tower-patch/fixtures), then the patches of rows 2263 and 2264, then
tower-patch/dume_ledger_setpr_replace_merged.patch, applied to a temp copy with `patch -p1` (no fuzz, no offset). Fake KV, a stub GitHub transport, no NATS.
A missing `patch` program is an error, never a skip."""
import asyncio, hashlib, importlib, os, shutil, subprocess, sys, tempfile, types, unittest

from test_ledger_setpr import BASE, BIF, KV, MODS, NOW, PR, ROW, Transport, rd_b

HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch")
PATCHES = [os.path.join(TP, "dume_ledger_remove_dispose.patch"), os.path.join(TP, "dume_ledger_setpr.patch"), os.path.join(TP, "dume_ledger_setpr_replace_merged.patch")]
OLD, NEW = 1104, 1105


def old_pr(merged="2026-12-07T07:00:00Z", state="closed"): return PR(OLD, title="Row 2244: first part", state=state, merged=merged)
def new_pr(merged="2026-12-08T07:00:00Z", state="closed"): return PR(NEW, title="Row 2244: last part", state=state, merged=merged)


class ReplaceMerged(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.saved = {m: sys.modules.get(m) for m in MODS}; c.path = list(sys.path)
        os.makedirs(os.path.join(c.tmp, "state"))
        for name, (src, sha) in BASE.items():
            assert hashlib.sha256(rd_b(src)).hexdigest().startswith(sha), "%s is not the pinned file" % src
            shutil.copy(src, os.path.join(c.tmp, name))
        for p in PATCHES:
            r = subprocess.run(["patch", "-p1", "-i", p], cwd=c.tmp, capture_output=True, text=True)
            assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, p + "\n" + r.stdout + r.stderr
        for m in MODS: sys.modules.pop(m, None)
        sys.path.insert(0, c.tmp); sys.modules["gh_shared"] = types.ModuleType("gh_shared")
        c.Q = importlib.import_module("dume_queue"); c.C = importlib.import_module("dume_consumer"); c.L = importlib.import_module("ledger_cmds")

    @classmethod
    def tearDownClass(c):
        sys.path[:] = c.path
        for m in MODS:
            sys.modules.pop(m, None)
            if c.saved[m] is not None: sys.modules[m] = c.saved[m]
        shutil.rmtree(c.tmp, ignore_errors=True)

    def setUp(self): self.log = os.path.join(self.tmp, "fixes.log")

    def req(self, row=2244, pr=NEW, replace=None, key=None):
        p = dict(pr=pr, repo=BIF)
        if replace is not None: p["replace_merged"] = replace
        return self.Q.validate(self.Q.request("ledger.setpr", "plan", row, p, "jarvis", "last merged PR of the row", key))

    def go(self, kv, req, tr, dry=False):
        async def opener(): return kv, kv
        return asyncio.run(self.C.execute_ledger(req, dry, opener=opener, log_path=self.log, now=NOW, call=tr))

    def tr(self, old=None, new=None):
        return Transport({"repos/%s/pulls/%d" % (BIF, OLD): old or old_pr(), "repos/%s/pulls/%d" % (BIF, NEW): new or new_pr()})

    def test_default_is_first_only_unchanged(self):
        for flag in (None, False):
            kv = KV({2244: ROW(pr=OLD)}); tr = self.tr(); res = self.go(kv, self.req(replace=flag), tr)
            self.assertEqual((res["status"], kv.writes, tr.paths), ("failed", 0, []), res)       # refused before any GitHub read
            self.assertIn("row 2244 has pr %d: ledger.setpr sets the first PR only" % OLD, res["detail"]["error"])
        kv = KV({2244: ROW()}); res = self.go(kv, self.req(), self.tr())
        self.assertEqual((res["status"], kv.writes, kv.row(2244)["pr"]), ("done", 1, NEW), res)   # a row with no PR still takes its first PR

    def test_replace_merged_takes_the_new_merged_pr(self):
        kv = KV({2244: ROW(pr=OLD)}); res = self.go(kv, self.req(replace=True), self.tr())
        self.assertEqual((res["status"], kv.writes), ("done", 1), res)
        d = kv.row(2244); self.assertEqual((d["pr"], d["pr_history"]), (NEW, [OLD]))
        self.assertEqual({k: v for k, v in d.items() if k not in ("pr", "pr_history", "fix_log")}, {k: v for k, v in ROW(pr=OLD).items() if k != "pr"})   # 0 other fields changed
        self.assertTrue(d["fix_log"][-1]["reason"].startswith("replace-merged: old PR %d (merged) -> new PR %d" % (OLD, NEW)), d["fix_log"][-1])
        self.assertEqual(d["fix_log"][-1]["cmd"], "setpr")

    def test_replace_merged_refuses_unmerged(self):
        cases = {"old PR still open": self.tr(old=old_pr(merged=None, state="open")),
                 "old PR closed and not merged": self.tr(old=old_pr(merged=None)),
                 "new PR still open": self.tr(new=new_pr(merged=None, state="open")),
                 "new PR closed and not merged": self.tr(new=new_pr(merged=None))}
        for name, tr in cases.items():
            kv = KV({2244: ROW(pr=OLD)}); res = self.go(kv, self.req(replace=True), tr)
            self.assertEqual((res["status"], kv.writes, kv.row(2244)["pr"]), ("failed", 0, OLD), (name, res))
            self.assertRegex(res["detail"]["error"], r"not merged|still open|not read", name)
        kv = KV({2244: ROW(pr=OLD)}); res = self.go(kv, self.req(replace=True), Transport({}))   # nothing readable: NOT CHECKED, nothing written
        self.assertEqual((res["status"], kv.writes), ("failed", 0)); self.assertIn("NOT CHECKED", res["detail"]["error"])

    def test_payload_validator_allows_only_the_one_flag(self):
        Q = self.Q
        for ok in (dict(pr=NEW, repo=BIF), dict(pr=NEW, repo=BIF, replace_merged=True), dict(pr=NEW, repo=BIF, replace_merged=False)):
            Q.validate(Q.request("ledger.setpr", "plan", 2244, ok, "jarvis", "r"))
        for bad in (dict(pr=NEW, repo=BIF, replace_merged="yes"), dict(pr=NEW, repo=BIF, replace_merged=1), dict(pr=NEW, repo=BIF, replace_merged=None),
                    dict(pr=NEW, repo=BIF, body_verified_by="x"), dict(pr=NEW, repo=BIF, replace_merged=True, evidence="x"), dict(pr=NEW, repo=BIF, first_only=False), dict(pr=NEW)):
            with self.assertRaises(Q.Invalid, msg=str(bad)): Q.validate(Q.request("ledger.setpr", "plan", 2244, bad, "jarvis", "r"))
        path = os.path.join(self.tmp, "state", "dume-allow.json")
        self.assertEqual([Q.allowed("ledger.setpr", who, path) for who in ("jarvis", "wanda", "parker", "cap", "romanoff")], [True, True, False, False, False])   # nothing new: same requesters as today

    def test_dry_replace_merged_writes_nothing(self):
        kv = KV({2244: ROW(pr=OLD)}); res = self.go(kv, self.req(replace=True), self.tr(), dry=True)
        self.assertEqual((res["status"], kv.writes, kv.row(2244)["pr"]), ("dry_run", 0, OLD), res)
        line = " ".join(res["detail"]["would"])
        self.assertIn("DRY RUN row 2244 setpr: pr %d -> %d" % (OLD, NEW), line); self.assertIn("old PR %d" % OLD, line); self.assertIn("new PR %d" % NEW, line)

    def test_the_client_carries_the_flag(self):
        src = open(os.path.join(self.tmp, "dume_cli.py")).read()
        self.assertIn('"replace_merged": True} if "--replace-merged" in a', src)   # dume ledger setpr ROW PR --repo R --replace-merged --reason T

if __name__ == "__main__":
    unittest.main()
