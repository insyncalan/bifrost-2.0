"""Row 1965 (piece of row 1878 AP3): a write to Merged or Released on a stage_numbering 2 row. The clone side (kv_ledger.plan_for_row) no longer refuses it; the evidence gate is the guard's (tower-patch/ledger_guard_stage_numbering.patch applied to a temp copy of tower-ref/ledger_guard.py). Pure rows, nothing live."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
REF = os.path.join(ROOT, "tower-ref")
PATCH = os.path.join(ROOT, "tower-patch", "ledger_guard_stage_numbering.patch")
from bifrost import kv_ledger  # noqa: E402

NC = kv_ledger.NotChecked
HEAD, H8, NOW = "a" * 40, "a" * 8, 1_800_000_000
READ = [(5, H8, "APPROVE", "Reader")]


def ks():
    return {"reads": {"by_cid": {}}, "closed_prs": {}}


def row(stage, sub=None, numbering="absent", evidence=False, **kw):
    r = dict(row=1, stage=stage, pr=7, owner="Owner-x", title="t", **kw)
    if sub is not None:
        r["sub_state"] = sub
    if numbering != "absent":
        r["stage_numbering"] = numbering
    if evidence:
        r["gh_state"] = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]})
    return r


def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        f = os.path.join(cls.tmp, "ledger_guard.py")
        shutil.copy(os.path.join(REF, "ledger_guard.py"), f)
        subprocess.run(["patch", "-s", f, PATCH], check=True)
        sys.path.insert(0, REF)
        cls.g = load("ledger_guard_stage7_numbering2_patched", f)

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(REF)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def chk(self, old, nd, wo=None):
        return self.g.stage7_check(old, nd, ks=ks(), by="x", now=NOW, wo=READ if wo is None else wo, commits={})

    def test_a_move_into_5_or_6_without_evidence_is_refused_on_numbering_2(self):
        for to in (5, 6):
            rec, miss = self.chk(row(4, "ready_to_merge", numbering=2), row(to, numbering=2), wo=[])
            self.assertIsNone(rec)
            self.assertTrue(miss, to)

    def test_a_move_into_5_or_6_with_evidence_is_written(self):
        for to in (5, 6):
            rec, miss = self.chk(row(4, "ready_to_merge", numbering=2, evidence=True), row(to, numbering=2))
            self.assertEqual(miss, [], to)
            self.assertEqual((rec["tests"], rec["read"], rec["pr"]), ("success", "APPROVE", 7))
        k = kv_ledger.plan_move(row(4, "ready_to_merge", numbering=2), "1", "5")
        self.assertEqual((k["changed"], k["new"]["stage"], k["new"]["stage_numbering"]), (True, 5, 2))
        k = kv_ledger.plan_move(row(5, numbering=2), "1", "6")
        self.assertEqual((k["changed"], k["new"]["stage"], k["new"]["stage_numbering"]), (True, 6, 2))

    def test_plan_for_row_has_no_temporary_refusal_and_a_merged_row_is_no_write(self):
        for r in (row(4, "ready_to_merge", numbering=2), row(3, "qa", numbering=2), row(2, numbering=2)):
            for step in ("5", "6", "merged", "released", 5, 6):
                with self.subTest(r=r, step=step):
                    to, sub = kv_ledger.plan_for_row(r, step)
                    self.assertEqual((to, sub), ({"5": 5, "merged": 5, 5: 5}.get(step, 6), None))
        merged = row(5, numbering=2)
        self.assertEqual(kv_ledger.plan_move(merged, "1", "5")["changed"], False)
        self.assertIsNone(kv_ledger.plan_move(merged, "1", "5")["new"])
        try:
            kv_ledger.plan_for_row(row(4, "ready_to_merge", numbering=2), 5)
        except NC as e:
            self.fail("refusal still raised: %s" % e)

    def test_numbering_1_gate_results_are_unchanged(self):
        for old, nd, evidence in ((6, 7, False), (6, 8, False), (6, 7, True), (7, 8, False), (2, 6, False), (6, 6, False)):
            with self.subTest(old=old, nd=nd, evidence=evidence):
                o, n = row(old, evidence=evidence), row(nd)
                a = self.chk(o, n)
                b = self.chk(o, n, wo=[])
                if nd in (7, 8) and old < 7:
                    self.assertEqual(a[1] == [], evidence)
                    self.assertTrue(b[1])
                else:
                    self.assertEqual((a, b), ((None, None), (None, None)))

    def test_the_gate_follows_the_engine_stage_not_the_number(self):
        rec, miss = self.chk(row(5, "qa"), row(5, numbering=2), wo=[])      # old Reads passed (engine 3..4) into the new Merged 5: gated
        self.assertEqual(rec, None)
        self.assertTrue(miss)
        self.assertEqual(self.chk(row(5, numbering=2), row(5, numbering=2), wo=[]), (None, None))      # already Merged: not gated
        self.assertEqual(self.chk(row(7), row(5, numbering=2), wo=[]), (None, None))      # the 7 -> 5 rewrite (step 5): not gated (Romanoff Q5)
        self.assertEqual(self.chk(row(8), row(6, numbering=2), wo=[]), (None, None))      # the 8 -> 6 rewrite: not gated

    def test_the_pinned_refusal_tests_are_converted_not_deleted(self):
        names = {"test_kv_merge_event.py": "test_a_numbering_2_row_is_refused_listed_not_raised_and_not_written",
                 "test_kv_stage_dual_write.py": "test_a_numbering_2_move_to_5_or_6_is_refused_and_writes_nothing_by_every_path"}
        for f, n in names.items():
            self.assertIn("def %s" % n, open(os.path.join(HERE, f)).read(), f)      # the test still exists under its name (intent kept); its body follows the new behaviour
