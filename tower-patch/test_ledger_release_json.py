"""Row 1939: ledger_release_json.patch applied to a temp copy of tower-ref/ledger.py. The release.json read is one derivation (gh_stage only) and refuses a missing, broken or stale file with a NOT CHECKED line.
Nothing here connects to NATS, GitHub or the tower; the patch is not applied to the live tower file."""
import asyncio, contextlib, difflib, io, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "ledger_release_json.patch")
BAD = ("put(", "write(", "subprocess", "urllib", "requests")
def rows(*rs): return {"at": 1000, "rels": {"v1.2": [dict(id=i, gh_stage=g, closed=c, tagged=t, title="t%d" % i) for i, g, c, t in rs]}}
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger.py"); shutil.copy(os.path.join(REF, "ledger.py"), c.f)
        subprocess.run(["patch", "-s", c.f, PATCH], check=True)
        sys.path.insert(0, REF); sys.path.insert(0, c.tmp)
        import importlib; c.m = importlib.import_module("ledger")
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); sys.path.remove(c.tmp); sys.modules.pop("ledger", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def rel_file(self, data):
        p = os.path.join(self.tmp, "release.json")
        with open(p, "w") as fh: fh.write(data if isinstance(data, str) else json.dumps(data))
        return p
class Derive(Base):
    def both(self, rel):
        p = self.rel_file(dict(rel, at=int(__import__("time").time()))); old = self.m.REL; self.m.REL = p
        try: return self.m.facts()[0], self.m.rel_stages(rel)
        finally: self.m.REL = old
    def test_closed_and_tagged_row_takes_gh_stage_in_both(self):
        f, s = self.both(rows((10, 7, True, True), (15, 8, True, True)))
        self.assertEqual(f, {10: (7, "release.json"), 15: (8, "release.json")}); self.assertEqual(s, {10: 7, 15: 8})
    def test_closed_row_with_no_gh_stage_gives_no_stage_in_either(self):
        f, s = self.both(rows((11, None, True, False), (14, None, True, True)))
        self.assertEqual((f, s), ({}, {}))
    def test_open_rows_keep_gh_stage_and_none_gives_no_fact(self):
        rel = rows((12, 4, False, False), (13, None, False, False)); p = self.rel_file(dict(rel, at=int(__import__("time").time()))); old = self.m.REL; self.m.REL = p
        try: f, meta, _ = self.m.facts()
        finally: self.m.REL = old
        self.assertEqual(f, {12: (4, "release.json")}); self.assertEqual(meta[12]["release"], "v1.2"); self.assertEqual(self.m.rel_stages(rel), {12: 4}); self.assertNotIn(13, meta)
class Read(Base):
    def test_missing_file_is_not_checked(self):
        p = os.path.join(self.tmp, "nope.json"); rel, line = self.m.read_release(p, 5000)
        self.assertIsNone(rel); self.assertTrue(line.startswith("NOT CHECKED: release.json is not readable:")); self.assertIn(p, line)
        for cmd in ("sync", "publish"): self.assertEqual(self.entry(cmd, p), (2, line, 0))
    def entry(self, cmd, path):
        """run main(cmd) with REL = path and a kv() that counts its calls: -> (exit code, printed text, kv calls)"""
        calls = []
        async def kv(create=False): calls.append(1); raise AssertionError("kv must not be reached")
        old = (self.m.REL, self.m.kv, sys.argv); self.m.REL, self.m.kv, sys.argv = path, kv, ["ledger.py", cmd]; out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                try: asyncio.run(self.m.main()); code = None
                except SystemExit as e: code = e.code
        finally: self.m.REL, self.m.kv, sys.argv = old
        return code, out.getvalue().strip(), len(calls)
    def test_broken_file_is_not_checked(self):
        for text in ("{", {"at": 1000, "rels": []}):
            rel, line = self.m.read_release(self.rel_file(text), 1000)
            self.assertIsNone(rel); self.assertTrue(line.startswith("NOT CHECKED: release.json is not usable:"), line)
            self.assertEqual(self.entry("sync", self.rel_file(text))[0::2], (2, 0))
    def test_age_limit_is_exact_and_a_missing_at_is_not_checked(self):
        p = self.rel_file({"at": 3200, "rels": {}}); self.assertEqual(self.m.read_release(p, 5000, 1800), ({"at": 3200, "rels": {}}, None))
        p = self.rel_file({"at": 3199, "rels": {}}); self.assertEqual(self.m.read_release(p, 5000, 1800), (None, "NOT CHECKED: release.json is 30 min old, the limit is 30 min"))
        p = self.rel_file({"rels": {}}); self.assertEqual(self.m.read_release(p, 5000, 1800), (None, "NOT CHECKED: release.json has no at"))
class Publish(Base):
    def test_unread_release_json_holds_the_row(self):
        self.assertEqual(self.m.verify_row(10, 8, "release.json", None, lambda n: None), (False, "NOT CHECKED: release.json was not read"))
        pr = lambda n: {"state": "open", "draft": False, "title": "Row 10", "body": "", "number": n}
        self.assertEqual(self.m.verify_row(10, 3, "PR 9 open", None, pr), (True, "PR 9 open"))
    def test_verification_against_a_read_file_is_unchanged(self):
        rm = {10: 8, 12: 4}
        self.assertEqual(self.m.verify_row(10, 8, "release.json", rm, None), (True, "release.json gives 8"))
        self.assertEqual(self.m.verify_row(12, 5, "set by x", rm, None), (False, "src 'set by x' not verifiable: release.json gives 4, ledger says 5"))
    def test_selection_and_batch_limit_unchanged(self):
        adv = [(12, 0, 3, "i1"), (13, 3, 4, "i2"), (14, 3, 4, "i3")]; byn = {12: {"status": "0 Ticket review"}, 13: {"status": "3 In reads"}, 14: {"status": "3 In reads"}}
        w, h = self.m.select_writes(adv, byn, {}, {14}, lambda r, ls, s: (True, "ok"))
        self.assertEqual(w, [(13, 3, 4, "i2")]); self.assertEqual(h, [(12, "board is Stage 0"), (14, "in ledger-skip.txt")])
        self.assertEqual((self.m.too_many(20, 0, False), self.m.too_many(21, 0, False), self.m.too_many(15, 6, True)), (False, True, False))
class Limits(Base):
    def test_patch_adds_no_write_and_stays_small(self):
        a = open(os.path.join(REF, "ledger.py")).read().splitlines(); b = open(self.f).read().splitlines()
        d = [l for l in difflib.unified_diff(a, b, lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")]
        self.assertLessEqual(len(d), 40)
        for l in d:
            if l.startswith("+"): self.assertFalse([w for w in BAD if w in l], l)
        compile("\n".join(b), "ledger.py", "exec")
if __name__ == "__main__": unittest.main()
