"""ledger_e_commands.patch (row 2056 E): `ledger.py cleardirty <row>|--all --reason TEXT [--by NAME] [--apply] [--force]` clears a dirty mark older than 1 h (I3); `ledger.py techdebt <row> on|off --reason TEXT [--by NAME] [--apply]` sets or removes the tech_debt mark (I13). Each is one guarded compare-and-set write.
The patch is applied to a temp copy of fixtures/ledger.live-51f00484.py (the live ledger.py of 05-12); ledger_guard comes from tower-ref. Fake KV, temp folders only: no NATS, no GitHub, no tower file is read or written."""
import asyncio, hashlib, importlib, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref")
FIXTURE = os.path.join(HERE, "fixtures", "ledger.live-51f00484.py"); PATCH = os.path.join(HERE, "ledger_e_commands.patch")
BASE_SHA_PREFIX = "51f00484ee1b"
HAVE = hashlib.sha256(open(FIXTURE, "rb").read()).hexdigest().startswith(BASE_SHA_PREFIX) and bool(shutil.which("patch"))
NOW = 1796450000
def row(n=1788, age=7200, **kw):
    d = dict(row=n, stage=5, release="1.4", title="t", owner="cap", pr=7, hold="", src="s", by="b", ts=1, stage_numbering=2, dirty=dict(fields=["stage"], rev=None, at=NOW - age), fix_log=[])
    d.update(kw); return d
class KV:
    def __init__(self, rows, bump_after_get=False): self.rows, self.rev, self.writes, self.bump = {str(k): v for k, v in rows.items()}, {str(k): 1 for k in rows}, [], bump_after_get
    async def get(self, k):
        e = type("E", (), dict(value=json.dumps(self.rows[str(k)]).encode(), revision=self.rev[str(k)]))()
        if self.bump: self.rev[str(k)] += 1
        return e
    async def update(self, k, data, last=None):
        if last != self.rev[str(k)]: raise RuntimeError("wrong last sequence: %s" % last)
        self.rows[str(k)] = json.loads(data); self.rev[str(k)] += 1; self.writes.append(str(k)); return self.rev[str(k)]
    async def keys(self): return list(self.rows)
@unittest.skipUnless(HAVE, "fixture or patch binary missing")
class ClearDirty(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger.py"); shutil.copy(FIXTURE, c.f)
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=c.tmp, capture_output=True, text=True); assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
        sys.path.insert(0, REF); sys.path.insert(0, c.tmp); sys.modules.pop("ledger", None)
        c.m = importlib.import_module("ledger")
        c.unpatched = tempfile.mkdtemp(); shutil.copy(FIXTURE, os.path.join(c.unpatched, "ledger.py"))
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); sys.path.remove(c.tmp); sys.modules.pop("ledger", None); shutil.rmtree(c.tmp, ignore_errors=True); shutil.rmtree(c.unpatched, ignore_errors=True)
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True); self.log = os.path.join(self.d, "fixes.log")
    def go(self, kv, args):
        out = []; L = {int(k): json.loads(json.dumps(v)) for k, v in kv.rows.items()}
        try: asyncio.run(self.m.cleardirty_run(kv, L, args, NOW, log_path=self.log, out=out.append)); code = 0
        except SystemExit as e: code = e.code if isinstance(e.code, int) else 1; out.append(str(e.code))
        return code, " | ".join(out)
    def test_the_command_is_new_red_first(self):
        self.assertNotIn("cleardirty", open(os.path.join(self.unpatched, "ledger.py")).read()); self.assertTrue(hasattr(self.m, "cleardirty_run"))
    def test_a_stale_dirty_mark_is_cleared_with_the_old_mark_in_fix_log_and_nothing_else_changes(self):
        kv = KV({1788: row()}); old = row()
        code, out = self.go(kv, ["1788", "--reason", "Keeper off", "--by", "lead-a", "--apply"])
        self.assertEqual((code, kv.writes), (0, ["1788"]), out); new = kv.rows["1788"]
        self.assertIsNone(new["dirty"]); self.assertEqual(new["fix_log"], [dict(cmd="cleardirty", by="lead-a", ts=NOW, reason="Keeper off", old=old["dirty"])])
        self.assertEqual({k: v for k, v in new.items() if k not in ("dirty", "fix_log")}, {k: v for k, v in old.items() if k not in ("dirty", "fix_log")})
        self.assertIn("OK row 1788 dirty cleared", out); self.assertEqual(len(open(self.log).read().splitlines()), 1)
    def test_dry_run_writes_nothing_and_no_log(self):
        kv = KV({1788: row()}); code, out = self.go(kv, ["1788", "--reason", "r", "--by", "x"])
        self.assertEqual((code, kv.writes, kv.rows["1788"]), (0, [], row())); self.assertIn("PLAN row 1788 would clear dirty", out); self.assertFalse(os.path.exists(self.log))
    def test_refused_cases_write_nothing(self):
        cases = {"no reason": (row(), ["1788", "--apply"], "needs --reason"), "flag as reason": (row(), ["1788", "--reason", "--apply"], "looks like a flag"), "blank reason": (row(), ["1788", "--reason", " ", "--apply"], "needs --reason"),
                 "fresh mark": (row(age=3600), ["1788", "--reason", "r", "--apply"], "not older than"), "no mark": (row(dirty=None), ["1788", "--reason", "r", "--apply"], "no readable dirty"),
                 "mark without at": (row(dirty=dict(fields=["stage"])), ["1788", "--reason", "r", "--apply"], "no readable dirty"), "bool at": (row(dirty=dict(fields=[], at=True)), ["1788", "--reason", "r", "--apply"], "no readable dirty"),
                 "no row": (None, ["1999", "--reason", "r", "--apply"], "not in the ledger"), "no target": (row(), ["--reason", "r", "--apply"], "usage")}
        for name, (r, args, want) in cases.items():
            kv = KV({1788: r} if r is not None else {1788: row()}); code, out = self.go(kv, args)
            self.assertEqual((code, kv.writes), (1, []), name); self.assertIn(want, out, name)
    def test_a_row_changed_after_the_read_is_refused_not_overwritten(self):
        kv = KV({1788: row()}, bump_after_get=True); code, out = self.go(kv, ["1788", "--reason", "r", "--apply"])
        self.assertEqual((code, kv.writes), (1, [])); self.assertIn("changed since it was read", out)
    def test_all_clears_only_the_stale_rows(self):
        kv = KV({1: row(1), 2: row(2, age=100), 3: row(3, dirty=None), 4: row(4, age=9000)}); code, out = self.go(kv, ["--all", "--reason", "r", "--by", "x", "--apply"])
        self.assertEqual((code, sorted(kv.writes)), (0, ["1", "4"]), out); self.assertEqual(kv.rows["2"]["dirty"], row(2, age=100)["dirty"]); self.assertIn("cleardirty: 2 row(s) cleared", out)
    def test_all_apply_lists_the_rows_before_the_first_write(self):
        kv = KV({1: row(1), 2: row(2, age=100), 4: row(4, age=9000)}); code, out = self.go(kv, ["--all", "--reason", "r", "--by", "x", "--apply"])
        self.assertEqual(code, 0, out); self.assertIn("LIST cleardirty will clear the dirty mark of 2 row(s): 1, 4", out)
        self.assertLess(out.index("LIST cleardirty"), out.index("OK row 1 "))
        kv = KV({2: row(2, age=100)}); code, out = self.go(kv, ["--all", "--reason", "r", "--by", "x", "--apply"]); self.assertNotIn("LIST", out)
    def test_more_than_20_rows_needs_force(self):
        kv = KV({n: row(n) for n in range(1, 24)}); code, out = self.go(kv, ["--all", "--reason", "r", "--by", "x", "--apply"])
        self.assertEqual((code, kv.writes), (0, [])); self.assertIn("above 20", out)
        code, out = self.go(kv, ["--all", "--reason", "r", "--by", "x", "--apply", "--force"]); self.assertEqual(len(kv.writes), 23)
    def td(self, kv, args):
        out = []
        try: asyncio.run(self.m.techdebt_run(kv, args, NOW, log_path=self.log, out=out.append)); code = 0
        except SystemExit as e: code = e.code if isinstance(e.code, int) else 1; out.append(str(e.code))
        return code, " | ".join(out)
    def test_techdebt_on_sets_the_mark_and_logs_the_old_value(self):
        kv = KV({1903: row(1903, release="", dirty=None)}); old = row(1903, release="", dirty=None)
        code, out = self.td(kv, ["1903", "on", "--reason", "Tech Debt row, release none (owner ruling 26-11)", "--by", "jarvis", "--apply"])
        self.assertEqual((code, kv.writes), (0, ["1903"]), out); new = kv.rows["1903"]
        self.assertIs(new["tech_debt"], True); self.assertEqual(new["fix_log"], [dict(cmd="techdebt", by="jarvis", ts=NOW, reason="Tech Debt row, release none (owner ruling 26-11)", old=None, new=True)])
        self.assertEqual({k: v for k, v in new.items() if k not in ("tech_debt", "fix_log")}, {k: v for k, v in old.items() if k not in ("tech_debt", "fix_log")}); self.assertIn("OK row 1903 tech_debt on", out)
    def test_techdebt_off_removes_it_and_dry_run_writes_nothing(self):
        kv = KV({1903: row(1903, tech_debt=True)}); code, out = self.td(kv, ["1903", "off", "--reason", "r", "--by", "x"])
        self.assertEqual((code, kv.writes), (0, [])); self.assertIn("PLAN row 1903 would set tech_debt off", out); self.assertFalse(os.path.exists(self.log))
        code, out = self.td(kv, ["1903", "off", "--reason", "r", "--by", "x", "--apply"]); self.assertNotIn("tech_debt", kv.rows["1903"]); self.assertEqual(kv.writes, ["1903"])
    def test_techdebt_refused_cases_write_nothing(self):
        cases = {"no reason": (row(), ["1788", "on", "--apply"], "needs --reason"), "bad flag": (row(), ["1788", "maybe", "--reason", "r", "--apply"], "usage"), "no flag": (row(), ["1788"], "usage"),
                 "already on": (row(tech_debt=True), ["1788", "on", "--reason", "r", "--apply"], "already on"), "already off": (row(), ["1788", "off", "--reason", "r", "--apply"], "already off"),
                 "no row": (None, ["1999", "on", "--reason", "r", "--apply"], "not in the ledger"),
                 "flag as reason": (row(), ["1788", "on", "--reason", "--apply"], "looks like a flag")}
        for name, (r, args, want) in cases.items():
            kv = KV({1788: r if r is not None else row()}); code, out = self.td(kv, args)
            self.assertEqual((code, kv.writes), (1, []), name); self.assertIn(want, out, name)
    def test_techdebt_on_a_changed_row_is_refused_not_overwritten(self):
        kv = KV({1788: row()}, bump_after_get=True); code, out = self.td(kv, ["1788", "on", "--reason", "r", "--apply"])
        self.assertEqual((code, kv.writes), (1, [])); self.assertIn("changed since it was read", out)
    def test_dispatch_names_both_commands(self):
        src = open(self.f).read(); self.assertIn('elif cmd == "techdebt": await techdebt_run(b, a[1:], now)', src); self.assertIn('elif cmd == "cleardirty"', src)
    def test_dispatch_names_the_command(self):
        self.assertIn('elif cmd == "cleardirty": await cleardirty_run(b, L, a[1:], now)', open(self.f).read())
if __name__ == "__main__": unittest.main()
