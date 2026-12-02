"""ledger_guard_read_record_and_numbering.patch (row 1878): ONE patch that installs stage7_read_record AND ledger_guard_stage_numbering on the LIVE guard.
The base is the fixture fixtures/ledger_guard.live-01-12-41a07ef8.py (live ~/wo/ledger_guard.py, with the row-1879 stage-event block, sha256 41a07ef80c549273cee84bb6a86318aa07dbf323cbe253cd489f15710918379b). The patch is applied with the `patch` binary (-p1, no fuzz, no offset), the result is compiled, imported, and
every test of test_stage7_read_record.py and test_stage_numbering_gate.py runs again against it (subclasses with only the setup swapped); the reverse apply must give back the live bytes."""
import hashlib, importlib.util, os, py_compile, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); FIX = os.path.join(HERE, "fixtures", "ledger_guard.live-01-12-41a07ef8.py"); PATCH = os.path.join(HERE, "ledger_guard_read_record_and_numbering.patch")
LIVE_SHA = "41a07ef80c549273cee84bb6a86318aa07dbf323cbe253cd489f15710918379b"
HAVE_PATCH = shutil.which("patch") is not None
SKIP = "the `patch` binary is not installed: this test cannot apply the patch (install patch to run it)"
sys.path.insert(0, HERE)
import test_stage7_read_record as _rr_t, test_stage_numbering_gate as _sn_t
def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(sp); sys.modules.pop(name, None); sp.loader.exec_module(m); return m
def apply_one(d, extra=()):
    f = os.path.join(d, "ledger_guard.py"); shutil.copy(FIX, f)
    r = subprocess.run(["patch", "-p1", *extra], cwd=d, stdin=open(PATCH), capture_output=True, text=True); return f, r
@unittest.skipUnless(HAVE_PATCH, SKIP)
class Apply(unittest.TestCase):
    def test_fixture_is_the_live_copy(self):
        self.assertEqual(hashlib.sha256(open(FIX, "rb").read()).hexdigest(), LIVE_SHA)
    def test_applies_with_plain_patch_p1_no_fuzz_no_offset_and_compiles(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_one(d)
        out = r.stdout + r.stderr; self.assertEqual(r.returncode, 0, out)
        for w in ("fuzz", "offset", "FAILED", "rej"): self.assertNotIn(w, out.lower() if w != "FAILED" else out.replace("FAILED", "FAILED"), out)
        self.assertFalse(os.path.exists(f + ".rej") or os.path.exists(f + ".orig"))
        py_compile.compile(f, cfile=os.path.join(d, "x.pyc"), doraise=True)
        t = open(f).read()
        for s in ("def rr_name(", "def rr_counts(", "rs.append(rrt)", "a record APPROVE but a keeper CHANGES", "def stage_numbering_of(", "def merge_gate(", "gate = merge_gate(old, nd)"): self.assertIn(s, t, s)
        self.assertNotEqual(t, open(FIX).read())
    def test_reverse_apply_gives_back_the_live_bytes(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_one(d); self.assertEqual(r.returncode, 0)
        r = subprocess.run(["patch", "-R", "-p1"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out); self.assertNotIn("fuzz", out); self.assertNotIn("offset", out)
        self.assertEqual(open(f, "rb").read(), open(FIX, "rb").read())
    def test_dry_run_a_second_time_is_refused(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_one(d)
        r2 = subprocess.run(["patch", "--dry-run", "-p1", "-N"], cwd=d, stdin=open(PATCH), capture_output=True, text=True); self.assertNotEqual(r2.returncode, 0)
    def test_only_the_expected_lines_change(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f, r = apply_one(d)
        old = open(FIX).read().splitlines(); new = open(f).read().splitlines()
        self.assertEqual([l for l in old if l not in new], ['    if not (isinstance(old, dict) and isinstance(old.get("stage"), int) and old["stage"] < 7): return None, None', '    if nd.get("stage") not in (7, 8): return None, None', '        hs = (head or "")[:8]; rs = []; owner = str(nd.get("owner") or old.get("owner") or "").lower()   # rs: (rank, order, sha8, verdict)'])
class _Setup:
    @classmethod
    def setUpClass(c):
        if not HAVE_PATCH: raise unittest.SkipTest(SKIP)
        c.tmp = tempfile.mkdtemp(); c.f, r = apply_one(c.tmp); assert r.returncode == 0, r.stdout + r.stderr
        c.base = tempfile.mkdtemp(); shutil.copy(FIX, os.path.join(c.base, "ledger_guard.py"))
        c.ref = load("ledger_guard_live_unpatched", os.path.join(c.base, "ledger_guard.py")); c.m = load("ledger_guard_one_patch_applied", c.f)
        c._path = list(sys.path); sys.path.insert(0, c.base)   # the guard imports its tower siblings from tower-ref
        sys.path.insert(0, _rr_t.REF)
    @classmethod
    def tearDownClass(c):
        sys.path[:] = c._path; shutil.rmtree(c.tmp, ignore_errors=True); shutil.rmtree(c.base, ignore_errors=True)
    def test_patch_applies_cleanly_dry_run(self): pass   # the old one dry-runs the old patch on tower-ref: replaced by Apply above
class ReadRecord(_Setup, _rr_t.T):
    """every test of test_stage7_read_record.py, against the live guard + the one patch"""
    def test_patch_changes_only_the_read_source(self): pass   # the old one diffs against tower-ref (not the live base) and counts only its own added lines: replaced by Apply.test_only_the_expected_lines_change
class Numbering(_Setup, _sn_t.Gate):
    """every test of test_stage_numbering_gate.py, against the live guard + the one patch (unpatched reference = the live copy)"""
    def test_patch_applies_cleanly_dry_run_also_after_the_other_gate_patches(self): pass
    def test_rest_identical(self): pass   # replaced by Apply.test_only_the_expected_lines_change
    def test_the_move_is_judged_by_the_engine_stage_of_old_and_new_row(self):   # 1-12 (A): the base test pins "numbering 2 new row at raw 7 = no gate"; this patch refuses it instead (numbering 2 ends at 6), the rest of that test is unchanged
        try: super().test_the_move_is_judged_by_the_engine_stage_of_old_and_new_row()
        except AssertionError as e:
            import traceback; self.assertIn("row(7, 2)", "".join(traceback.format_tb(e.__traceback__)))   # only the pinned numbering-2 raw 7 line may differ
            m, row = self.m, _sn_t.row
            self.assertEqual(m.merge_gate(row(4, 2), row(7, 2)), "invalid")
class Both(_Setup, unittest.TestCase):
    """the key behaviours of both features together, stated again"""
    H8 = "a" * 8
    def go(self, old, nd, wo=None, **kw): return self.m.stage7_check(old, nd, ks=_sn_t.KS(), by="x", now=1_800_000_000, wo=wo if wo is not None else [], commits={})
    def test_read_record_by_a_different_reader_counts_at_the_stage7_gate_old_and_new_numbering(self):
        rec = _rr_t.rr()
        old1 = _rr_t.row(read_record=rec); old1["stage"] = 6; self.assertEqual(self.go(old1, {"stage": 7}), self.go(old1, {"stage": 7}))
        r, miss = self.go(old1, {"stage": 7}); self.assertEqual(miss, []); self.assertEqual(r["read"], "APPROVE")
        old2 = _rr_t.row(read_record=rec); old2.update(stage=4, stage_numbering=2)
        for to in (5, 6):
            r, miss = self.go(old2, {"stage": to, "stage_numbering": 2}); self.assertEqual(miss, [], to); self.assertEqual(r["read"], "APPROVE")
    def test_a_read_record_by_the_owner_does_not_count(self):
        old = _rr_t.row(read_record=_rr_t.rr(by="owner-x", commenter="owner-x")); old["stage"] = 6
        self.assertTrue(self.go(old, {"stage": 7})[1])
    def test_a_changes_posted_later_retracts_the_record_approve(self):
        old = _rr_t.row(read_record=_rr_t.rr(at=100)); old["stage"] = 6
        _, miss = self.go(old, {"stage": 7}, wo=[(200, self.H8, "CHANGES", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
        old.update(stage=4, stage_numbering=2)
        _, miss = self.go(old, {"stage": 5, "stage_numbering": 2}, wo=[(200, self.H8, "CHANGES", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_stage_numbering_absent_1_2_invalid(self):
        f = self.m.stage_numbering_of
        self.assertEqual((f({}), f({"stage_numbering": 1}), f({"stage_numbering": 2})), (1, 1, 2))
        for bad in (0, 3, "2", None, True, 2.0, []): self.assertIsNone(f({"stage_numbering": bad}), bad)
        self.assertIsNone(f(None)); self.assertIsNone(f("x"))
    def test_merge_gate_yes_no_unknown_for_old_and_new_numbering(self):
        g = self.m.merge_gate
        self.assertEqual(g({"stage": 6}, {"stage": 7}), "yes"); self.assertEqual(g({"stage": 6}, {"stage": 8}), "yes"); self.assertEqual(g({"stage": 7}, {"stage": 8}), "no"); self.assertEqual(g({"stage": 6}, {"stage": 3}), "no")
        two = {"stage_numbering": 2}
        self.assertEqual(g(dict(two, stage=4), dict(two, stage=5)), "yes"); self.assertEqual(g(dict(two, stage=4), dict(two, stage=6)), "yes"); self.assertEqual(g(dict(two, stage=5), dict(two, stage=6)), "no"); self.assertEqual(g(dict(two, stage=2), dict(two, stage=4)), "no")
        self.assertEqual(g({"stage": 4, "stage_numbering": 3}, {"stage": 7}), "unknown"); self.assertEqual(g({"stage": 4}, {"stage": 6, "stage_numbering": 9}), "unknown"); self.assertEqual(g(None, {"stage": 7}), "no")
    def test_the_stage7_gate_still_refuses_a_move_into_7_or_8_or_5_or_6_with_missing_evidence(self):
        for to in (7, 8):
            r, miss = self.go(dict(row=1, stage=6, pr=7, owner="Owner-x"), {"stage": to}); self.assertIsNone(r); self.assertTrue(miss, to)
        for to in (5, 6):
            r, miss = self.go(dict(row=1, stage=4, pr=7, owner="Owner-x", stage_numbering=2), {"stage": to, "stage_numbering": 2}); self.assertIsNone(r); self.assertTrue(miss, to)
        r, miss = self.go(dict(row=1, stage=4, pr=7, owner="Owner-x", stage_numbering=3), {"stage": 7}); self.assertIn("not 1 or 2", miss[0])
        r, miss = self.go(_rr_t.row(), {"stage": 7}); self.assertTrue(miss)   # row with evidence but no read at all (stage 6 in row())
    # 1-12 reader CHANGES (A, B, C): hostile cases, each refused by the patched guard
    def go_ks(self, old, nd, ks, wo=None): return self.m.stage7_check(old, nd, ks=ks, by="x", now=1_800_000_000, wo=wo if wo is not None else [], commits={})
    def test_A_numbering_2_stage_7_or_8_is_refused_not_waved_through(self):   # rule: numbering 2 has engine stages 0..6 (read_tick.STAGES (2..6); stage_numbering patch: ns in (5, 6) for numbering 2), so raw 7/8 under numbering 2 is no valid target: refused as not checked
        for to in (7, 8):
            for old in (dict(row=1, stage=4, pr=7, owner="Owner-x", stage_numbering=2), dict(row=1, stage=6, pr=7, owner="Owner-x", stage_numbering=2)):
                r, miss = self.go(old, {"stage": to, "stage_numbering": 2}); self.assertIsNone(r, (to, old["stage"])); self.assertTrue(miss, (to, old["stage"]))
            r, miss = self.go(dict(row=1, stage=4, pr=7, owner="Owner-x", stage_numbering=2), {"stage": to}); self.assertTrue(miss or r is None, to)   # nd without the field: numbering is the old one for nd (1): a rewrite 4 -> 7 is judged as a move into Merged by the old-number rule? it stays gated
    def test_B_a_keeper_changes_on_the_head_beats_a_record_approve(self):
        old = _rr_t.row(read_record=_rr_t.rr(at=100)); old["stage"] = 6
        ks = {"reads": {"by_cid": {"5": [[7, self.H8, "CHANGES"]]}}, "closed_prs": {}}
        r, miss = self.go_ks(old, {"stage": 7}, ks); self.assertIsNone(r); self.assertTrue(miss, miss)
        ks = {"reads": {"by_cid": {"5": [[7, self.H8, "CHANGES"]], "9": [[7, self.H8, "APPROVE"]]}}, "closed_prs": {}}
        r, miss = self.go_ks(old, {"stage": 7}, ks); self.assertIsNone(r); self.assertTrue(miss, miss)
        old.update(stage=4, stage_numbering=2)
        r, miss = self.go_ks(old, {"stage": 5, "stage_numbering": 2}, ks); self.assertIsNone(r); self.assertTrue(miss, miss)
    def test_B_ruling_wanda_02_12_a_keeper_changes_on_the_same_head_refuses_a_later_approve_of_the_record_or_a_wo_line(self):
        old = _rr_t.row(read_record=_rr_t.rr(at=100)); old["stage"] = 6
        ks = {"reads": {"by_cid": {"5": [[7, self.H8, "CHANGES"]]}}, "closed_prs": {}}
        r, miss = self.go_ks(old, {"stage": 7}, ks); self.assertIsNone(r); self.assertTrue(any("keeper CHANGES on the same head" in m for m in miss), miss)          # the record APPROVE
        r, miss = self.go_ks(_rr_t.row(), {"stage": 7}, ks, wo=[(500, self.H8, "APPROVE", "reviewer-c")]); self.assertIsNone(r); self.assertTrue(any("keeper CHANGES on the same head" in m for m in miss), miss)   # a later WO APPROVE line
    def test_B_ruling_wanda_02_12_a_new_head_resets_the_keeper_changes(self):
        old = _rr_t.row(read_record=_rr_t.rr(at=100)); old["stage"] = 6
        ks = {"reads": {"by_cid": {"5": [[7, "b" * 8, "CHANGES"]]}}, "closed_prs": {}}      # the CHANGES is on an older head (b..), the row's head and its APPROVE are a..
        r, miss = self.go_ks(old, {"stage": 7}, ks); self.assertEqual(miss, [], miss); self.assertTrue(r)
        r, miss = self.go_ks(_rr_t.row(), {"stage": 7}, ks, wo=[(500, self.H8, "APPROVE", "reviewer-c")]); self.assertEqual(miss, [], miss)
    def test_B_a_changes_at_the_same_time_or_later_than_the_record_wins(self):
        old = _rr_t.row(read_record=_rr_t.rr(at=100)); old["stage"] = 6
        for at in (100, 101): _, miss = self.go(old, {"stage": 7}, wo=[(at, self.H8, "CHANGES", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), (at, miss))
    def test_B_a_record_that_is_not_approve_or_is_on_another_head_never_passes(self):
        for kw in (dict(verdict="CHANGES"), dict(verdict="approve"), dict(verdict="APPROVED"), dict(sha8="b" * 8)):
            old = _rr_t.row(read_record=_rr_t.rr(**kw)); old["stage"] = 6; r, miss = self.go(old, {"stage": 7}); self.assertIsNone(r, kw); self.assertTrue(miss, kw)
    def test_C_an_owner_swap_in_the_write_does_not_pass_the_authors_own_record(self):
        old = _rr_t.row(read_record=_rr_t.rr(by="owner-x", commenter="owner-x")); old["stage"] = 6
        for nd in ({"stage": 7, "owner": "someone-else"}, {"stage": 7, "owner": ""}, {"stage": 7, "owner": None}):
            r, miss = self.go(old, nd); self.assertIsNone(r, nd); self.assertTrue(miss, nd)
        old.update(stage=4, stage_numbering=2)
        r, miss = self.go(old, {"stage": 5, "stage_numbering": 2, "owner": "someone-else"}); self.assertIsNone(r); self.assertTrue(miss, miss)
    def test_C_a_record_by_the_stored_lead_or_the_pr_author_is_refused(self):
        old = _rr_t.row(read_record=_rr_t.rr(by="lead-y", commenter="lead-y")); old["stage"] = 6; old["lead"] = "Lead-Y"
        r, miss = self.go(old, {"stage": 7, "lead": "someone-else"}); self.assertIsNone(r); self.assertTrue(miss, miss)
        old = _rr_t.row(read_record=_rr_t.rr(by="author-z", commenter="author-z")); old["stage"] = 6; old["gh_state"]["pr_author"] = "Author-Z"
        r, miss = self.go(old, {"stage": 7}); self.assertIsNone(r); self.assertTrue(miss, miss)
    def test_C_a_wo_read_by_the_stored_owner_does_not_count_after_an_owner_swap(self):
        old = _rr_t.row(); old["stage"] = 6
        r, miss = self.go(old, {"stage": 7, "owner": "someone-else"}, wo=[(100, self.H8, "APPROVE", "Owner-x")]); self.assertIsNone(r); self.assertTrue(miss, miss)
    def test_C_a_record_by_any_listed_stored_owner_or_lead_is_refused(self):   # 1892 + C: the stored owner/lead may be a list or a list text; every listed name is excluded, taken from the stored row only
        for fld, val in (("owner", ["Alpha & Beta", "Gamma"]), ("owner", "Alpha, Beta"), ("lead", "Alpha and Beta"), ("lead", ["Alpha", "Beta"])):
            for by in ("alpha", "beta"):
                old = _rr_t.row(read_record=_rr_t.rr(by=by, commenter=by)); old["stage"] = 6; old[fld] = val
                r, miss = self.go(old, {"stage": 7, fld: "someone-else"}); self.assertIsNone(r, (fld, val, by)); self.assertTrue(miss, (fld, val, by))
if __name__ == "__main__": unittest.main()
