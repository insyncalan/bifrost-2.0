"""stage7_read_record.patch applied to a temp copy of tower-ref/ledger_guard.py: stage7_check on pure inputs with the row's read_record as a read source."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "stage7_read_record.patch")
HEAD = "a" * 40; H8 = "a" * 8
KS = lambda: {"reads": {"by_cid": {}}, "closed_prs": {}}
def row(**kw):
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]})
    return dict(dict(row=1, stage=6, pr=7, owner="Owner-x", gh_state=g), **kw)
def rr(**kw): return dict(dict(sha8=H8, verdict="APPROVE", by="Reader", commenter="Reader", at=100), **kw)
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
    def gate(self, r, wo=None, ks=None, nd=None, now=None, old_rr=True):
        old = dict(r, stage=6); n = dict({"stage": 7}, **(nd or {}))
        if not old_rr: old.pop("read_record", None)
        return self.m.stage7_check(old, n, ks=ks or KS(), by="x", now=now, wo=wo if wo is not None else [], commits={})
    def test_patch_applies_cleanly_dry_run(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), f)
        self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0)
    def test_approve_on_exact_head_passes(self):
        rec, miss = self.gate(row(read_record=rr())); self.assertEqual(miss, []); self.assertEqual(rec["read"], "APPROVE")
    def test_iso_at_is_not_counted_the_writer_stores_a_number(self):
        _, miss = self.gate(row(read_record=rr(at="2026-12-01T01:00:00Z"))); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_a_later_wo_changes_beats_an_older_record_approve(self):
        _, miss = self.gate(row(read_record=rr(at=100)), wo=[(200, H8, "CHANGES", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_a_later_record_approve_beats_an_older_wo_changes(self):
        rec, miss = self.gate(row(read_record=rr(at=300)), wo=[(200, H8, "CHANGES", "reviewer-b")]); self.assertEqual(miss, []); self.assertEqual(rec["read"], "APPROVE")
    def test_a_later_wo_approve_beats_an_older_record_changes(self):
        rec, miss = self.gate(row(read_record=rr(verdict="CHANGES", at=100)), wo=[(200, H8, "APPROVE", "reviewer-b")]); self.assertEqual(miss, [])
    def test_changes_refused(self):
        _, miss = self.gate(row(read_record=rr(verdict="CHANGES"))); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_other_head_refused(self):
        _, miss = self.gate(row(read_record=rr(sha8="c" * 8))); self.assertTrue(any("read on the final head" in m and "none recorded" in m for m in miss), miss)
    def test_reader_is_owner_refused(self):
        _, miss = self.gate(row(read_record=rr(by="owner-x"))); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_relay_login_as_reader_refused(self):      # row 1892: a record signed by a relay login (by == commenter) is not a read
        for by in ("dume", "insyncalan", "DUME", "dume[bot]", "insyncalan[bot]"):
            _, miss = self.gate(row(read_record=rr(by=by, commenter=by))); self.assertTrue(any("none recorded" in m for m in miss), (by, miss))
    def test_relay_signed_changes_record_still_blocks(self):      # row 1892: only an APPROVE by a relay login is refused; a CHANGES by one still counts as the latest read
        for by in ("dume", "insyncalan", "DUME"):
            _, miss = self.gate(row(read_record=rr(by=by, commenter=by, verdict="CHANGES", at=300)), wo=[(200, H8, "APPROVE", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), (by, miss))
    def test_changes_record_by_a_name_that_is_not_a_plain_login_blocks(self):      # row 1892: any CHANGES blocks, also by dume[bot], 'the dume', fullwidth, zero-width
        for by in ("dume[bot]", "insyncalan[bot]", "Dume[BOT]", "the dume", "\uff44\uff55\uff4d\uff45[bot]", "du\u200bme[bot]", "Re ader"):
            _, miss = self.gate(row(read_record=rr(by=by, commenter=by, verdict="CHANGES", at=300)), wo=[(200, H8, "APPROVE", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), (by, miss))
            self.assertEqual(self.gate(row(read_record=rr(by=by, commenter=by, verdict="CHANGES", at=100)), wo=[(200, H8, "APPROVE", "reviewer-b")])[1], [], by)      # an older CHANGES: the newer APPROVE stands, like a person's
            _, miss = self.gate(row(read_record=rr(by=by, commenter=by, verdict="APPROVE", at=300))); self.assertTrue(any("none recorded" in m for m in miss), (by, miss))      # an APPROVE by such a name never counts
    def test_changes_record_by_a_relay_login_blocks_whatever_the_commenter(self):      # row 1892
        for by in ("dume", "insyncalan", "DUME", "\uff44\uff55\uff4d\uff45", "du\u200bme"):
            _, miss = self.gate(row(read_record=rr(by=by, commenter="Poster", verdict="CHANGES", at=300)), wo=[(200, H8, "APPROVE", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), (by, miss))
            self.assertEqual(self.gate(row(read_record=rr(by=by, commenter="Poster", verdict="CHANGES", at=100)), wo=[(200, H8, "APPROVE", "reviewer-b")])[1], [], by)
            _, miss = self.gate(row(read_record=rr(by=by, commenter="Poster", verdict="APPROVE", at=300))); self.assertTrue(any("none recorded" in m for m in miss), (by, miss))
        _, miss = self.gate(row(read_record=rr(by="Reader", commenter="Poster", verdict="CHANGES", at=300)), wo=[(200, H8, "APPROVE", "reviewer-b")]); self.assertFalse(any("is CHANGES, not APPROVE" in m for m in miss), miss)      # a person's CHANGES keeps by == commenter
    def test_changes_record_with_no_readable_time_blocks_a_wo_approve(self):      # row 1892: a stored CHANGES with at None, 0, -1, text, nan, bool or in the future is a BLOCKER; its signer rule is unchanged
        wo = [(200, H8, "APPROVE", "reviewer-b")]
        for at in (None, 0, -1, "x", float("nan"), 5e12, True):
            for by, com in (("dume", "dume"), ("dume", "Poster"), ("dume[bot]", "dume[bot]"), ("the dume", "the dume"), ("Reader", "Reader")):
                _, miss = self.gate(row(read_record=rr(by=by, commenter=com, verdict="CHANGES", at=at)), wo=wo); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), (at, by, com, miss))
        for by, com in (("Reader", "Poster"), ("owner-x", "owner-x")):      # a person with another commenter, or the owner: unchanged, does not count
            _, miss = self.gate(row(read_record=rr(by=by, commenter=com, verdict="CHANGES", at=None)), wo=wo); self.assertEqual(miss, [], (by, com))
        self.assertEqual(self.gate(row(read_record=rr(by="dume", commenter="dume", verdict="CHANGES", at=100)), wo=wo)[1], [])      # a good-time older CHANGES: the APPROVE stands
    def test_approve_record_with_no_readable_time_is_unchanged(self):
        for at in (None, 0, -1, "x", float("nan"), 5e12):
            _, miss = self.gate(row(read_record=rr(verdict="APPROVE", at=at))); self.assertTrue(any("none recorded" in m for m in miss), (at, miss))
    def test_no_read_record_refused_as_before(self):
        _, miss = self.gate(row()); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_malformed_record_not_counted(self):
        for bad in (rr(by=""), rr(by=None), rr(verdict="MAYBE"), rr(sha8="abc"), rr(at=None), rr(at=float("nan")), rr(at=True), "x"):
            self.assertTrue(self.gate(row(read_record=bad))[1], bad)
    def test_keeper_and_wo_reads_still_work(self):
        self.assertEqual(self.gate(row(), wo=[(5, H8, "APPROVE", "Reader")])[1], [])
        ks = KS(); ks["reads"]["by_cid"] = {"3": [[7, H8, "APPROVE"]]}; self.assertEqual(self.gate(row(), ks=ks)[1], [])
    def test_latest_read_on_exact_head_decides(self):
        _, miss = self.gate(row(read_record=rr(verdict="CHANGES")), wo=[(5, H8, "APPROVE", "Reader")]); self.assertTrue(miss)
        self.assertEqual(self.gate(row(read_record=rr()), wo=[(5, H8, "CHANGES", "Reader")])[1], [])
    # --- reviewer A READ bifrost #601 b37a64c2 (CHANGES HIGH) ---
    def test_HIGH_a_record_in_the_row_being_written_does_not_count(self):
        _, miss = self.gate(row(), nd=dict(read_record=rr())); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_HIGH_new_data_cannot_replace_an_old_changes_record(self):
        _, miss = self.gate(row(read_record=rr(verdict="CHANGES")), nd=dict(read_record=rr(verdict="APPROVE", at=500))); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_at_in_the_future_is_not_counted(self):
        _, miss = self.gate(row(read_record=rr(at=2000)), now=1000); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_at_equal_to_now_counts_and_after_the_move_does_not(self):
        self.assertEqual(self.gate(row(read_record=rr(at=1000)), now=1000)[1], [])
        self.assertTrue(self.gate(row(read_record=rr(at=1000.5)), now=1000)[1])
    def test_at_zero_or_negative_is_not_counted(self):
        for a in (0, -5): self.assertTrue(self.gate(row(read_record=rr(at=a)), now=1000)[1], a)
    def test_commenter_missing_is_not_counted(self):
        r_ = rr(); r_.pop("commenter"); _, miss = self.gate(row(read_record=r_)); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_commenter_other_than_by_is_not_counted(self):
        _, miss = self.gate(row(read_record=rr(commenter="Reviewer-a"))); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_commenter_equals_by_ignoring_case_and_space(self):
        self.assertEqual(self.gate(row(read_record=rr(commenter=" reader ")))[1], [])
    def test_equal_at_changes_wins_over_approve_wo_side(self):
        _, miss = self.gate(row(read_record=rr(at=200)), wo=[(200, H8, "CHANGES", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_equal_at_changes_wins_over_approve_record_side(self):
        _, miss = self.gate(row(read_record=rr(verdict="CHANGES", at=200)), wo=[(200, H8, "APPROVE", "reviewer-b")]); self.assertTrue(any("is CHANGES, not APPROVE" in m for m in miss), miss)
    def test_equal_at_two_approves_pass_and_an_older_changes_never_overrides(self):
        self.assertEqual(self.gate(row(read_record=rr(at=200)), wo=[(200, H8, "APPROVE", "reviewer-b")])[1], [])
        self.assertEqual(self.gate(row(read_record=rr(at=300)), wo=[(299, H8, "CHANGES", "reviewer-b")])[1], [])
    # --- reviewer A READ #604 CHANGES: normalised names (same rules as engine/bifrost/read_record.py), keeper CHANGES rule ---
    ZW = "\u200b"; CYR = "R\u0435ader"
    def test_name_function_is_the_engine_one(self):
        sys.path.insert(0, os.path.join(HERE, "..", "engine"))
        try:
            from bifrost import read_record as e
            for t in ("Reader", " reader ", "Rea" + self.ZW + "der", "\uff32eader", self.CYR, "\u212aeeper", "a" * 39, "a" * 40, "", None, 5, "-x", "x\n", "r\u00e9", "Re\u00adader"):
                self.assertEqual(self.m.rr_name(t), e.norm_name(t), repr(t))
        finally: sys.path.remove(os.path.join(HERE, "..", "engine"))
    def test_zero_width_in_by_or_commenter_is_the_same_name(self):
        self.assertEqual(self.gate(row(read_record=rr(by="Rea" + self.ZW + "der", commenter="reader")))[1], [])
        self.assertEqual(self.gate(row(read_record=rr(commenter="Reader\ufeff")))[1], [])
    def test_confusable_or_overlong_name_is_not_counted(self):
        for kw in (dict(by=self.CYR, commenter=self.CYR), dict(commenter=self.CYR), dict(by="a" * 40, commenter="a" * 40)):
            _, miss = self.gate(row(read_record=rr(**kw))); self.assertTrue(any("none recorded" in m for m in miss), kw)
    def test_zero_width_owner_lookalike_is_the_owner(self):
        _, miss = self.gate(row(read_record=rr(by="O" + self.ZW + "wner-x", commenter="Owner-x"))); self.assertTrue(any("none recorded" in m for m in miss), miss)
    def test_KSTATE_RULE_later_or_equal_changes_by_a_second_reader_beats_the_record_approve(self):
        for at, ok in ((299, True), (300, False), (301, False)):      # WO/record reads carry an `at`: the latest decides, equal at CHANGES wins
            _, miss = self.gate(row(read_record=rr(at=300)), wo=[(at, H8, "CHANGES", "reviewer-b")]); self.assertEqual(miss == [], ok, (at, miss))
    # --- ruling (a): ANY keeper-state CHANGES on the final head blocks a record APPROVE, whatever the record's `at`. Replaces the two pins "keeper reads never beat a rank-1 read":
    #     test_a_keeper_read_never_beats_a_record_or_a_wo_read_on_the_same_head and test_KSTATE_RULE_a_keeper_state_changes_has_no_at_and_does_not_block_a_record_approve ---
    KCH = lambda self, sha8=H8, pr=7: {"reads": {"by_cid": {"5": [[pr, sha8, "CHANGES"]]}}, "closed_prs": {}}
    def test_RULING_a_keeper_changes_blocks_a_later_record_approve(self):
        for at in (1, 100, 10 ** 6):
            _, miss = self.gate(row(read_record=rr(at=at)), ks=self.KCH(), now=10 ** 7); self.assertTrue(any("keeper CHANGES" in m and "ruling (a)" in m for m in miss), (at, miss))
    def test_RULING_a_keeper_changes_on_another_head_does_not_block(self):
        self.assertEqual(self.gate(row(read_record=rr()), ks=self.KCH(sha8="c" * 8))[1], [])
        self.assertEqual(self.gate(row(read_record=rr()), ks=self.KCH(pr=8))[1], [])
    def test_RULING_a_keeper_approve_alone_is_unchanged(self):
        ks = KS(); ks["reads"]["by_cid"] = {"3": [[7, H8, "APPROVE"]]}; self.assertEqual(self.gate(row(), ks=ks)[1], [])
        self.assertEqual(self.gate(row(read_record=rr()), ks=ks)[1], [])
    def test_RULING_a_keeper_approve_counts_for_nothing_newer_than_a_rank1_changes(self):
        ks = KS(); ks["reads"]["by_cid"] = {"3": [[7, H8, "APPROVE"]]}
        self.assertTrue(self.gate(row(read_record=rr(verdict="CHANGES", at=1)), ks=ks)[1])
        self.assertTrue(self.gate(row(), ks=ks, wo=[(1, H8, "CHANGES", "Second")])[1])
    def test_RULING_no_keeper_read_is_unchanged(self):
        self.assertEqual(self.gate(row(read_record=rr()))[1], []); self.assertTrue(self.gate(row())[1])
    def test_RULING_a_keeper_changes_blocks_a_wo_approve_on_the_same_head(self):   # Wanda 02-12 (WO-M40805/M40828): same head only
        _, miss = self.gate(row(), ks=self.KCH(), wo=[(5, H8, "APPROVE", "Reader")]); self.assertTrue(miss)
    def test_patch_changes_only_the_read_source(self):
        a = open(os.path.join(REF, "ledger_guard.py")).read().splitlines(); b = open(self.f).read().splitlines()
        self.assertFalse([x for x in a if x not in b]); self.assertEqual(len([x for x in b if x not in a]), 42)      # nothing of the gate removed; added 42: rr_fold 5 + rr_owner_names 22 + the helper defs rr_name and rr_counts (with docstrings, 11 lines) + 4 gate lines (read_record comment, rrt, append, the ruling (a) elif)
        self.assertTrue(any("read_record" in x for x in b if x not in a))
if __name__ == "__main__": unittest.main()
