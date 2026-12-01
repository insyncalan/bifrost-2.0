"""ledger_guard_stage_numbering.patch applied to a temp copy of tower-ref/ledger_guard.py: the stage 7 gate decides by the ENGINE stage and the row's stage_numbering (row 1878): a move that ends at Merged (old 7, new 5) or Released (old 8, new 6) needs the same evidence in both numberings; old rows decide exactly as before; a numbering that is not 1 or 2 is refused (not checked)."""
import importlib.util, itertools, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "ledger_guard_stage_numbering.patch")
HEAD = "a" * 40; H8 = "a" * 8; NOW = 1_800_000_000
KS = lambda: {"reads": {"by_cid": {}}, "closed_prs": {}}
GOOD_READ = [(5, H8, "APPROVE", "Reader")]
def gh(**kw):
    return dict(dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]}), **kw)
def row(stage, numbering="absent", sub=None, evidence=True, **kw):
    r = dict(row=1, stage=stage, pr=7, owner="Owner-x")
    if evidence: r["gh_state"] = gh()
    if numbering != "absent": r["stage_numbering"] = numbering
    if sub is not None: r["sub_state"] = sub
    return dict(r, **kw)
def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), c.f)
        subprocess.run(["patch", "-s", c.f, PATCH], check=True)
        sys.path.insert(0, REF)
        c.ref = load("ledger_guard_ref_unpatched", os.path.join(REF, "ledger_guard.py")); c.m = load("ledger_guard_numbering_patched", c.f)
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); shutil.rmtree(c.tmp, ignore_errors=True)
    def chk(self, mod, old, nd, wo=None):
        return mod.stage7_check(old, nd, ks=KS(), by="x", now=NOW, wo=GOOD_READ if wo is None else wo, commits={})
    def test_patch_applies_cleanly_dry_run_also_after_the_other_gate_patches(self):
        for pre in ([], ["stage7_read_record.patch"], ["ledger_guard_bifrost_ci.patch"], ["stage7_read_record.patch", "ledger_guard_bifrost_ci.patch"]):
            d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), f)
            for p in pre: subprocess.run(["patch", "-s", f, os.path.join(HERE, p)], check=True)
            self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0, pre)
    def test_the_unpatched_gate_lets_a_numbering_2_move_to_5_or_6_through_the_bug_this_closes(self):
        for to in (5, 6): self.assertEqual(self.chk(self.ref, row(4, 2), row(to, 2, evidence=False)), (None, None))
    def test_old_rows_decide_exactly_as_before_over_every_old_stage_value_and_sub_state(self):
        stages = [-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, None, True, "7", 7.0]; subs = [None, "qa", "ready_to_merge", "rework", "x"]; n = 0
        for numbering_old, numbering_new in itertools.product(("absent", 1), repeat=2):
            for ev in (True, False):
                for s_old, sub, s_new in itertools.product(stages, subs, stages):
                    old = row(s_old, numbering_old, sub, ev); nd = {"stage": s_new}
                    if numbering_new != "absent": nd["stage_numbering"] = numbering_new
                    a = self.chk(self.ref, old, dict(nd)); b = self.chk(self.m, old, dict(nd)); n += 1
                    self.assertEqual(a, b, (s_old, sub, s_new, numbering_old, numbering_new, ev))
        self.assertEqual(n, 4 * 2 * 15 * 5 * 15)
    def test_old_rows_with_a_non_row_old_or_no_stage_are_still_not_gated(self):
        for old in (None, {}, "x", dict(row=1), dict(stage="6")):
            self.assertEqual(self.chk(self.ref, old, {"stage": 7}), self.chk(self.m, old, {"stage": 7}) )
    def test_move_into_merged_needs_the_evidence_in_both_numberings(self):
        # the same old row (engine stage Ready to Merge) and the same evidence variants: old 7/8 and new 5/6 give the SAME answer
        variants = {
            "good": dict(),
            "no pr and no disposition": dict(pr=None, evidence=False),
            "pr not merged": dict(gh=gh(pr_state="open", merged_at=None)),
            "tests failing": dict(gh=gh(checks={"runs": [["Tests passed", "failure", 1]]})),
            "no check data": dict(gh=gh(checks=None)),
            "no merge sha": dict(gh=gh(merge_sha=None)),
            "no head": dict(gh=gh(head_sha=None)),
            "not planned with a reason": dict(pr=None, evidence=False, disposition={"kind": "not-planned", "reason": "r"}),
            "not planned without a reason": dict(pr=None, evidence=False, disposition={"kind": "not-planned", "reason": " "}),
        }
        for name, v in variants.items():
            for wo in (GOOD_READ, []):
                def mk(stage, numbering):
                    r = row(stage, numbering, evidence=v.get("evidence", True)); r.pop("gh_state", None)
                    if "gh" in v: r["gh_state"] = v["gh"]
                    elif v.get("evidence", True): r["gh_state"] = gh()
                    if "pr" in v: r["pr"] = v["pr"]
                    if "disposition" in v: r["disposition"] = v["disposition"]
                    return r
                for old_s, new_s, old_to, new_to in ((6, 4, 7, 5), (6, 4, 8, 6)):
                    old1 = mk(old_s, "absent"); old2 = mk(new_s, 2)
                    a = self.chk(self.m, old1, dict(old1, stage=old_to), wo); b = self.chk(self.m, old2, dict(old2, stage=new_to, stage_numbering=2), wo)
                    self.assertEqual(a[1], b[1], (name, wo)); self.assertEqual((a[0] is None), (b[0] is None), (name, wo))
                    if name == "good" and wo is GOOD_READ: self.assertEqual(b[1], []); self.assertIsNotNone(b[0])
                    if name == "good" and not wo: self.assertTrue(b[1])
                    if name in ("no pr and no disposition", "pr not merged", "tests failing", "no check data", "no merge sha", "no head", "not planned without a reason"): self.assertTrue(b[1], name)
                    if name == "not planned with a reason": self.assertEqual(b[1], []); self.assertEqual(b[0]["disposition"], "not-planned")
    def test_numbering_2_move_to_5_and_to_6_is_refused_without_evidence_and_passes_with_it(self):
        for to in (5, 6):
            bad = row(4, 2, evidence=False)
            rec, miss = self.chk(self.m, bad, dict(bad, stage=to, stage_numbering=2)); self.assertIsNone(rec); self.assertTrue(miss, to)
            good = row(4, 2)
            rec, miss = self.chk(self.m, good, dict(good, stage=to, stage_numbering=2)); self.assertEqual(miss, []); self.assertEqual((rec["tests"], rec["read"], rec["merge_sha"]), ("success", "APPROVE", "b" * 40))
            rec, miss = self.chk(self.m, good, dict(good, stage=to, stage_numbering=2), wo=[]); self.assertIsNone(rec); self.assertTrue(any("read on the final head" in m for m in miss), miss)
    def test_the_move_is_judged_by_the_engine_stage_of_old_and_new_row(self):
        g = lambda old, nd, wo=None: self.chk(self.m, old, nd, wo=[] if wo is None else wo)
        none = (None, None)
        # numbering 2 row already Merged (5) -> Released (6): already past the gate, as old 7 -> 8
        self.assertEqual(g(row(5, 2), row(6, 2)), none); self.assertEqual(g(row(7), row(8)), none)
        # numbering 2: below Merged (0..4) -> 5/6 meets the gate (the evidence is missing here: read not given)
        for s in (0, 1, 2, 3, 4):
            for to in (5, 6): self.assertTrue(g(row(s, 2), row(to, 2))[1], (s, to))
        # numbering 2 moves that do not end at Merged/Released are not gated
        for to in (0, 1, 2, 3, 4): self.assertEqual(g(row(2, 2), row(to, 2)), none)
        # an old row at raw 5 (Reads passed) or raw 6 (Merge ready) moved into numbering 2 Merged/Released still meets the gate; it is not 'already merged' by the number
        self.assertTrue(g(row(5), row(5, 2))[1]); self.assertTrue(g(row(6), row(6, 2))[1]); self.assertTrue(g(row(6), row(5, 2))[1])
        # the rewrite 7 -> 5 and 8 -> 6 keeps the same engine stage: no gate
        self.assertEqual(g(row(7), row(5, 2)), none); self.assertEqual(g(row(8), row(6, 2)), none); self.assertEqual(g(row(7), row(6, 2)), none)
        # a new row at raw 7 under numbering 2 is not Merged/Released by the engine rule (outside 0..6): this gate does not decide it
        self.assertEqual(g(row(4, 2), row(7, 2)), none)
    def test_a_numbering_that_is_not_1_or_2_is_not_checked_and_refused_for_a_move_that_could_end_merged(self):
        for bad in (3, 0, -1, "2", "1", None, True, False, 2.0, [], {}, 99):
            for to in (5, 6, 7, 8):
                rec, miss = self.chk(self.m, row(4, 2), dict(row(4), stage=to, stage_numbering=bad))
                self.assertIsNone(rec); self.assertEqual(len(miss), 1, (bad, to)); self.assertIn("is not 1 or 2", miss[0]); self.assertIn("not checked", miss[0])
                if to in (7, 8):   # the new row is numbering 1 (absent) here, so only 7/8 end at Merged/Released; the old row's unknown numbering cannot be judged
                    rec, miss = self.chk(self.m, row(4, bad), dict(row(4), stage=to))
                    self.assertIsNone(rec); self.assertEqual(len(miss), 1, (bad, to)); self.assertIn("is not 1 or 2", miss[0])
            for to in (0, 1, 2, 3, 4, None):   # cannot end at Merged/Released in any numbering: not a gate decision
                self.assertEqual(self.chk(self.m, row(2, 2), dict(row(2), stage=to, stage_numbering=bad)), (None, None), (bad, to))
        # an old row already merged (raw 7 under numbering 1) moving to an unknown numbering is still refused: not checked, never waved through
        self.assertTrue(self.chk(self.m, row(7), dict(row(7), stage=5, stage_numbering=3))[1])
    def test_a_numbering_2_old_row_at_a_stage_outside_0_to_6_is_not_checked(self):
        rec, miss = self.chk(self.m, row(7, 2), dict(row(7, 2), stage=5, stage_numbering=2)); self.assertIsNone(rec); self.assertIn("is not 1 or 2", miss[0])
    def test_the_numbering_helper_agrees_with_the_engine_function(self):
        sys.path.insert(0, os.path.join(HERE, "..", "engine"))
        try:
            from bifrost import kv_ledger
        finally:
            sys.path.pop(0)
        for r in ({}, {"stage_numbering": 1}, {"stage_numbering": 2}, {"stage_numbering": 3}, {"stage_numbering": None}, {"stage_numbering": True}, {"stage_numbering": "2"}, {"stage_numbering": 2.0}, {"stage_numbering": 0}, None, "x", []):
            self.assertEqual(self.m.stage_numbering_of(r), kv_ledger.numbering_of(r), r)
    def test_rest_identical(self):
        old = open(os.path.join(REF, "ledger_guard.py")).read().splitlines(); new = open(self.f).read().splitlines()
        self.assertEqual([l for l in old if l not in new], ['    if not (isinstance(old, dict) and isinstance(old.get("stage"), int) and old["stage"] < 7): return None, None', '    if nd.get("stage") not in (7, 8): return None, None'])
if __name__ == "__main__": unittest.main()
