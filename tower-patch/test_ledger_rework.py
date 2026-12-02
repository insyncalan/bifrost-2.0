"""ledger_rework.patch applied to a temp copy of tower-ref/ledger.py: `ledger.py rework <row> --reason TEXT [--by NAME] [--apply]` moves a row at stage 7 or 8 whose newest done-check is NOT-COMPLETE back to stage 2,
through one guarded compare-and-set write. Fake KV, temp folders only: no NATS, no GitHub, no tower file is read or written. Run alone: cd tower-patch && python3 -m unittest test_ledger_rework (CI does not run tower-patch tests)."""
import asyncio, importlib, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref")
OLD_GATE7 = {"pr": 500, "by": "x", "ts": 5}
def row(stage=7, **kw):
    d = dict(row=1788, stage=stage, release="1.5", title="t", owner="stark", pr=500, hold="", src="s", by="b", ts=1, gate7=dict(OLD_GATE7), gh_state={"pr": 500}, fix_log=[])
    d.update(kw); return d
class KV:
    """the in-memory ITEMS bucket: get gives the value and revision, update is compare-and-set on `last`; `bump_after_get` moves the revision after a read (another writer)"""
    def __init__(self, rows, bump_after_get=False): self.rows, self.rev, self.writes, self.bump = {str(k): v for k, v in rows.items()}, {str(k): 1 for k in rows}, [], bump_after_get
    async def get(self, k):
        e = type("E", (), dict(value=json.dumps(self.rows[str(k)]).encode(), revision=self.rev[str(k)]))()
        if self.bump: self.rev[str(k)] += 1
        return e
    async def update(self, k, data, last=None):
        if last != self.rev[str(k)]: raise RuntimeError("wrong last sequence: %s" % last)
        self.rows[str(k)] = json.loads(data); self.rev[str(k)] += 1; self.writes.append(str(k)); return self.rev[str(k)]
    async def keys(self): return list(self.rows)
class Rework(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger.py"); shutil.copy(os.path.join(REF, "ledger.py"), c.f)
        subprocess.run(["patch", "-s", c.f, os.path.join(HERE, "ledger_rework.patch")], check=True)
        sys.path.insert(0, REF); sys.path.insert(0, c.tmp)
        c.m = importlib.import_module("ledger")
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); sys.path.remove(c.tmp); sys.modules.pop("ledger", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True); self.log = os.path.join(self.d, "fixes.log")
    def dc(self, r, first="NOT-COMPLETE-DONECHECK abc12345 by Romanoff"):
        if first is not None:
            with open(os.path.join(self.d, "%s.md" % r), "w") as f: f.write(first + "\nAPPROVE-DONECHECK 0000aaaa by Romanoff\n")
    def run_cmd(self, kv, args, now=100):
        out = []
        try: asyncio.run(self.m.rework_run(kv, args, now, dc_dir=self.d, log_path=self.log, out=out.append)); code = 0
        except SystemExit as e: code = e.code if isinstance(e.code, int) else 1; out.append(str(e.code))
        return code, " | ".join(out)
    def logged(self):
        try:
            with open(self.log) as fh: return [l for l in fh.read().splitlines() if l]
        except OSError: return []
    def test_a_stage_7_and_a_stage_8_row_end_at_2_with_the_log(self):
        for r, st in ((1788, 7), (1792, 8)):
            self.dc(r); kv = KV({r: row(stage=st, row=r)})
            code, out = self.run_cmd(kv, [str(r), "--reason", "done-check withdrawn", "--by", "jarvis", "--apply"])
            self.assertEqual((code, kv.writes), (0, [str(r)]), out); new = kv.rows[str(r)]; old = row(stage=st, row=r)
            self.assertEqual(new["stage"], 2); self.assertNotIn("gate7", new)
            self.assertEqual(new["rework_log"], dict(by="jarvis", ts=100, reason="done-check withdrawn", old_stage=st, old_pr=500, old_gate7=OLD_GATE7)); self.assertEqual(len(new["rework_log"]), 6)
            moved = {"stage", "gate7", "rework_log", "src", "by", "ts", "dirty"}
            self.assertEqual({k: v for k, v in new.items() if k not in moved}, {k: v for k, v in old.items() if k not in moved})
            self.assertIn("OK row %d reworked %d -> 2 (reason: done-check withdrawn)" % (r, st), out)
    def test_seven_cases_are_refused_and_write_nothing(self):
        cases = {"no reason": (row(), ["1788", "--apply"], "needs --reason"), "blank reason": (row(), ["1788", "--reason", "  ", "--apply"], "needs --reason"),
                 "stage 2": (row(stage=2), ["1788", "--reason", "r", "--apply"], "needs 7 or 8"), "stage 6": (row(stage=6), ["1788", "--reason", "r", "--apply"], "needs 7 or 8"),
                 "pinned": (row(pin={"by": "w"}), ["1788", "--reason", "r", "--apply"], "pinned or held"), "held": (row(hold="lead"), ["1788", "--reason", "r", "--apply"], "pinned or held")}
        for name, (r, args, want) in cases.items():
            self.dc(1788); kv = KV({1788: r}); code, out = self.run_cmd(kv, args)
            self.assertEqual((code, kv.writes), (1, []), name); self.assertIn("REFUSED", out, name); self.assertIn(want, out, name)
        self.dc(1788, first="APPROVE-DONECHECK abc12345 by Romanoff"); kv = KV({1788: row()}); code, out = self.run_cmd(kv, ["1788", "--reason", "r", "--apply"])
        self.assertEqual((code, kv.writes), (1, [])); self.assertIn("done-check is not NOT-COMPLETE", out)
        os.remove(os.path.join(self.d, "1788.md")); kv = KV({1788: row()}); code, out = self.run_cmd(kv, ["1788", "--reason", "r", "--apply"])
        self.assertEqual((code, kv.writes), (1, [])); self.assertIn("done-check is not NOT-COMPLETE", out)
        self.assertEqual(self.logged(), [])
    def test_the_move_is_one_guarded_cas_write(self):
        self.dc(1788); kv = KV({1788: row()}); self.run_cmd(kv, ["1788", "--reason", "r", "--apply"]); self.assertEqual(kv.writes, ["1788"])
        self.dc(1792); kv = KV({1792: row(row=1792)}, bump_after_get=True)
        code, out = self.run_cmd(kv, ["1792", "--reason", "r", "--apply"])
        self.assertEqual((code, kv.writes, kv.rows["1792"]["stage"]), (1, [], 7), out); self.assertIn("REFUSED", out)
        with open(self.f) as fh: src = fh.read().split("async def rework_row", 1)[1].split("\nasync def ", 1)[0]
        self.assertIn("ledger_guard.write(", src); self.assertIn('mode="update"', src); self.assertIn("last=", src)
        for w in ("rb.put(", "rb.update(", "rb.create(", "rb.delete(", "rb.purge(", "b.put(", "b.update(", "b.create("): self.assertNotIn(w, src.replace("rb.get(", ""))
    def test_release_is_kept_and_gate7_is_written_again_at_the_next_merge(self):
        self.dc(1792); kv = KV({1792: row(stage=8, row=1792, release="1.5")}); self.run_cmd(kv, ["1792", "--reason", "r", "--apply"])
        self.assertEqual(kv.rows["1792"]["release"], "1.5"); self.assertNotIn("gate7", kv.rows["1792"])
        sys.path.insert(0, REF)
        import ledger_guard
        new = dict(kv.rows["1792"], stage=7, pr=501, gh_state=dict(pr=501, pr_state="merged", merged_at="x", head_sha="a" * 40, checks=None))
        rec, miss = ledger_guard.stage7_check(kv.rows["1792"], new, by="jarvis", now=5)
        self.assertIsNotNone(miss)   # the gate runs again for a move to 7 (it is not skipped because of an old gate7): it names what is missing for the new PR
        self.assertTrue(miss)
    def test_dry_by_default_and_apply_writes_once(self):
        self.dc(1788); kv = KV({1788: row()}); code, out = self.run_cmd(kv, ["1788", "--reason", "r"])
        self.assertEqual((code, kv.writes, kv.rows["1788"]["stage"]), (0, [], 7), out); self.assertIn("PLAN row 1788 would go 7 -> 2 (dry; add --apply)", out)
        code, out = self.run_cmd(kv, ["1788", "--reason", "r", "--apply"]); self.assertEqual((code, kv.writes), (0, ["1788"]), out)
    def test_one_log_line_per_applied_rework(self):
        self.dc(1788); kv = KV({1788: row()}); self.run_cmd(kv, ["1788", "--reason", "r"]); self.assertEqual(self.logged(), [])
        self.run_cmd(KV({1788: row(pin={"by": "w"})}), ["1788", "--reason", "r", "--apply"]); self.assertEqual(self.logged(), [])
        self.run_cmd(kv, ["1788", "--reason", "why not complete", "--by", "jarvis", "--apply"]); lines = self.logged(); self.assertEqual(len(lines), 1, lines)
        f = lines[0].split("\t"); self.assertEqual((f[1], f[2], f[3]), ("rework", "row 1788", "by jarvis")); self.assertIn("reason: why not complete", lines[0])
if __name__ == "__main__": unittest.main()
