"""stage7_read_record.patch applied to a temp copy of tower-ref/ledger_guard.py: stage7_check on pure inputs with the row's read_record as a read source."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "stage7_read_record.patch")
HEAD = "a" * 40; H8 = "a" * 8
KS = lambda: {"reads": {"by_cid": {}}, "closed_prs": {}}
def row(**kw):
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]})
    return dict(dict(row=1, stage=6, pr=7, owner="Cap", gh_state=g), **kw)
def rr(**kw): return dict(dict(sha8=H8, verdict="APPROVE", by="Hawkeye", at=100), **kw)
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), c.f)
        subprocess.run(["patch", "-s", c.f, PATCH], check=True)
        sys.path.insert(0, REF); sys.path.insert(0, c.tmp)
        import importlib; c.m = importlib.import_module("ledger_guard")
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); sys.path.remove(c.tmp); sys.modules.pop("ledger_guard", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def gate(self, r, wo=None, ks=None):
        old = dict(r, stage=6); return self.m.stage7_check(old, {"stage": 7}, ks=ks or KS(), by="x", wo=wo if wo is not None else [], commits={})
    def test_patch_applies_cleanly_dry_run(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), f)
        self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0)
    def test_approve_on_exact_head_passes(self):
        rec, miss = self.gate(row(read_record=rr())); self.assertEqual(miss, []); self.assertEqual(rec["read"], "APPROVE")
    def test_iso_at_is_not_counted_the_writer_stores_a_number(self):
        _, miss = self.gate(row(read_record=rr(at="2026-12-01T01:00:00Z"))); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_a_later_wo_changes_beats_an_older_record_approve(self):
        _, miss = self.gate(row(read_record=rr(at=100)), wo=[(200, H8, "CHANGES", "Wanda")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_a_later_record_approve_beats_an_older_wo_changes(self):
        rec, miss = self.gate(row(read_record=rr(at=300)), wo=[(200, H8, "CHANGES", "Wanda")]); self.assertEqual(miss, []); self.assertEqual(rec["read"], "APPROVE")
    def test_a_later_wo_approve_beats_an_older_record_changes(self):
        rec, miss = self.gate(row(read_record=rr(verdict="CHANGES", at=100)), wo=[(200, H8, "APPROVE", "Wanda")]); self.assertEqual(miss, [])
    def test_a_keeper_read_never_beats_a_record_or_a_wo_read_on_the_same_head(self):
        ks = {"reads": {"by_cid": {"5": [[7, H8, "CHANGES"]]}}, "closed_prs": {}}
        rec, miss = self.gate(row(read_record=rr(at=100)), ks=ks); self.assertEqual(miss, [])
    def test_changes_refused(self):
        _, miss = self.gate(row(read_record=rr(verdict="CHANGES"))); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_other_head_refused(self):
        _, miss = self.gate(row(read_record=rr(sha8="c" * 8))); self.assertTrue(any("read on the final head" in m and "none recorded" in m for m in miss), miss)
    def test_reader_is_owner_refused(self):
        _, miss = self.gate(row(read_record=rr(by="cap"))); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_no_read_record_refused_as_before(self):
        _, miss = self.gate(row()); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_malformed_record_not_counted(self):
        for bad in (rr(by=""), rr(by=None), rr(verdict="MAYBE"), rr(sha8="abc"), rr(at=None), rr(at=float("nan")), rr(at=True), "x"):
            self.assertTrue(self.gate(row(read_record=bad))[1], bad)
    def test_keeper_and_wo_reads_still_work(self):
        self.assertEqual(self.gate(row(), wo=[(5, H8, "APPROVE", "Hawkeye")])[1], [])
        ks = KS(); ks["reads"]["by_cid"] = {"3": [[7, H8, "APPROVE"]]}; self.assertEqual(self.gate(row(), ks=ks)[1], [])
    def test_latest_read_on_exact_head_decides(self):
        _, miss = self.gate(row(read_record=rr(verdict="CHANGES")), wo=[(5, H8, "APPROVE", "Hawkeye")]); self.assertTrue(miss)
        self.assertEqual(self.gate(row(read_record=rr()), wo=[(5, H8, "CHANGES", "Hawkeye")])[1], [])
    def test_patch_changes_only_the_read_source(self):
        a = open(os.path.join(REF, "ledger_guard.py")).read().splitlines(); b = open(self.f).read().splitlines()
        self.assertFalse([x for x in a if x not in b]); self.assertEqual(len([x for x in b if x not in a]), 2)
if __name__ == "__main__": unittest.main()
