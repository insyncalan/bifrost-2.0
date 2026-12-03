"""ledger_kv_fields.patch applied to a temp copy of tower-ref/ledger.py: engine_view over every (stage, sub_state) pair, and no write path added."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref")
SUBS = (None, "qa", "ready_to_merge", "rework")
def expect(s, sub):
    if s in (0, 1, 2, 7, 8): return ({0: 0, 1: 1, 2: 2, 7: 5, 8: 6}[s], False) if sub is None else (None, False)
    if sub == "qa": return (3, False) if s in (3, 4, 5) else (None, False)
    if sub in ("ready_to_merge", "rework"): return 4, False
    return (4 if s == 6 else 3), True
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger.py"); shutil.copy(os.path.join(REF, "ledger.py"), c.f)
        subprocess.run(["patch", "-s", c.f, os.path.join(HERE, "ledger_kv_fields.patch")], check=True)
        sys.path.insert(0, REF); sys.path.insert(0, c.tmp)
        import importlib; c.m = importlib.import_module("ledger")
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); sys.path.remove(c.tmp); sys.modules.pop("ledger", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def test_all_pairs(self):
        for s in range(9):
            for sub in SUBS:
                row = {"stage": s} if sub is None else {"stage": s, "sub_state": sub}
                self.assertEqual(self.c_view(row), expect(s, sub), (s, sub))
    def c_view(self, row): return self.m.engine_view(row)
    def test_same_rules_as_the_engine_kv_ledger(self):
        sys.path.insert(0, os.path.join(HERE, "..", "engine"))
        try:
            from bifrost import kv_ledger
        finally:
            sys.path.pop(0)
        for s in range(9):
            for sub in SUBS:
                old = {"stage": s} if sub is None else {"stage": s, "sub_state": sub}
                # an old-numbered row (no stage_numbering): the engine ledger refuses it; the tower view reads it by its current (old-number) rules
                with self.assertRaises(kv_ledger.NotChecked, msg=(s, sub)):
                    kv_ledger.engine_view(old)
                self.assertEqual(self.m.engine_view(old), expect(s, sub), (s, sub))
        # the new-numbered rows (stage_numbering 2, stage 0..6): both views agree where the tower view reads the number the same way
        for s in range(7):
            for sub in SUBS:
                new = {"stage": s, "stage_numbering": 2} if sub is None else {"stage": s, "stage_numbering": 2, "sub_state": sub}
                if s in (0, 1, 2):
                    self.assertEqual(self.m.engine_view(new), kv_ledger.engine_view(new), (s, sub))
                else:      # stages 3..6: the engine ledger reads the new numbers itself (the tower view reads the old ones), pinned here so no pair goes unchecked
                    self.assertEqual(kv_ledger.engine_view(new), {(3, None): (3, True), (3, "qa"): (3, False), (4, None): (4, True), (4, "rework"): (4, False), (4, "ready_to_merge"): (4, False), (5, None): (5, False), (6, None): (6, False)}.get((s, sub), (None, False)), (s, sub))
    def test_bad_rows(self):
        for r in ({}, {"stage": 9}, {"stage": -1}, {"stage": "3"}, {"stage": True}, {"stage": 3, "sub_state": "x"}, None): self.assertEqual(self.m.engine_view(r), (None, False), r)
    def test_stage_names_and_numbers_kept(self):
        self.assertEqual(self.m.STAGE_NAMES_KV[7], "Merged"); self.assertEqual(sorted(self.m.STAGE_NAMES_KV), list(range(9)))
        self.assertEqual([self.m.nm(i) for i in range(9)], [self.m.STAGE_NAMES_KV[i] for i in range(9)])
    def test_patch_adds_docs_and_the_view_only(self):
        a = open(os.path.join(REF, "ledger.py")).read().splitlines(); b = open(self.f).read().splitlines()
        added = [x for x in b if x not in a]; self.assertFalse([x for x in a if x not in b])
        text = "\n".join(added)
        for w in ("sub_state", "ready_hash", "entry_head", "builder", "absent = default"): self.assertIn(w, text)
        for w in ("ledger_guard.write(", ".put(", ".update(", ".create("): self.assertNotIn(w, text.replace("written only through ledger_guard.write", ""))
if __name__ == "__main__": unittest.main()
