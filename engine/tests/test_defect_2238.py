"""Row 2238 (Bifrost 2.0 defect): merge_gate must refuse a non-int old or new stage and an unknown gh_state with a named line, never skip it and never raise.
The guard file itself is tower-owned: the change is tower-patch/ledger_guard_stage_types_2238.patch, applied here to a temp copy of the repo fixture
tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py (neither file in the repo is edited). Scratch bucket, temp dirs, no KV, no network."""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import guard_refusal_proof as gp  # noqa: E402

FIX = os.path.join(ROOT, "tower-patch", "fixtures", "ledger_guard.live-03-12-3c76e6df.py")
PATCH = os.path.join(ROOT, "tower-patch", "ledger_guard_stage_types_2238.patch")
HEAD, H8 = "a" * 40, "a" * 8


class FailingPut(gp.ScratchKV):
    async def update(self, key, data, last=None):
        raise RuntimeError("store down")


def row(stage, **kw):
    r = dict(row=9001, stage=stage, stage_numbering=2, owner="Scratch-owner", title="scratch row")
    r.update(kw)
    return r


def merged_gh(**kw):
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1]]})
    g.update(kw)
    return g


class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        base = os.path.join(c.tmp, "base", "ledger_guard.py")
        new = os.path.join(c.tmp, "new", "ledger_guard.py")
        for p in (base, new):
            os.makedirs(os.path.dirname(p))
            shutil.copy(FIX, p)
        subprocess.run(["patch", "-s", new, PATCH], check=True)
        c.old, why = gp.load_guard(base)
        assert c.old, why
        c.g, why = gp.load_guard(new)
        assert c.g, why

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def try_write(self, old_row, new_row, kv=None, g=None):
        """-> (exception or None, bucket before, bucket after). The old row is stored raw (a hostile old stage is stored as it is)."""
        g = g or self.g
        kv = kv or gp.ScratchKV()
        asyncio.run(gp.ScratchKV.put(kv, "9001", json.dumps(old_row).encode()))
        before = dict(kv.store)
        err = None
        with gp.scratch(g):
            g.stage0_lint = lambda r: (True, "")
            try:
                asyncio.run(g.write(g.GuardedKV(kv), "9001", new_row, by="t2238", cmd="t", mode="update", last=before["9001"][1], log_path=g.LOG))
            except Exception as e:
                err = e
        return err, before, dict(kv.store)

    def refused(self, old_row, new_row, *words):
        err, before, after = self.try_write(old_row, new_row)
        self.assertIsInstance(err, self.g.Stage7GateRefused, repr(err))
        for w in words:
            self.assertIn(w, str(err))
        self.assertEqual(before, after)   # the old row is kept byte for byte
        return str(err)

    def test_a_bad_old_stage_is_refused_with_a_named_line(self):
        bad = ["2", 2.0, True, None, [2]]
        for v in bad:
            with self.subTest(old=v):
                self.assertNotEqual(self.old.merge_gate(row(v), row(5)), "invalid")   # the gap: the unpatched gate skips it (or lets a bool through) with no named refusal
                self.assertEqual(self.g.merge_gate(row(v), row(5)), "invalid")
                self.refused(row(v), row(5), "old stage", repr(v))
        self.assertEqual(len(bad), 5)

    def test_a_bad_new_stage_is_refused_with_a_named_line(self):
        bad = ["2", 2.0, True, False, None, 10 ** 30]
        for v in bad:
            with self.subTest(new=v):
                self.assertEqual(self.g.merge_gate(row(4), row(v)), "invalid")
                self.refused(row(4), row(v), "new stage", repr(v)[:40])
        self.assertEqual(len(bad), 6)
        self.assertNotEqual(self.old.merge_gate(row(4), row(True)), "invalid")   # unpatched: no named refusal for a bool

    def test_out_of_range_ints_are_refused_and_0_to_6_pass(self):
        for v in (-1, 7, 8, 10 ** 30):
            with self.subTest(v=v):
                self.assertEqual(self.g.merge_gate(row(v), row(5)), "invalid")
                self.assertEqual(self.g.merge_gate(row(4), row(v)), "invalid")
                self.refused(row(4), row(v), "new stage")
        for v in range(7):
            with self.subTest(v=v):
                self.assertNotEqual(self.g.merge_gate(row(v), row(v)), "invalid")
                self.assertIsNone(self.g.stage_problem(row(v), row(v)))
        err, before, after = self.try_write(row(2), row(3))   # a plain 2 -> 3 is written as before
        self.assertIsNone(err)
        self.assertEqual(json.loads(after["9001"][0])["stage"], 3)

    def test_an_unknown_gh_state_is_refused_not_raised(self):
        with self.assertRaises(Exception):   # the gap: the unpatched gate raises on a gh_state text
            self.old.stage7_check(row(4), row(5, pr=7, gh_state="MERGED"), ks={}, wo=[], commits={})
        cases = [("MERGED", None), (42, None), ([], None), (None, "merged!"), (None, 42), (None, ""), (None, "MERGED")]
        self.assertEqual(len(cases), 7)
        for gs, ps in cases:
            with self.subTest(gh_state=gs, pr_state=ps):
                nd = row(5, pr=7, gh_state=gs if ps is None else merged_gh(pr_state=ps))
                rec, miss = self.g.stage7_check(row(4), nd, ks={}, wo=[], commits={})
                self.assertIsNone(rec)
                self.assertTrue(miss and any("gh_state" in m for m in miss), miss)
        # the old row's gh_state is checked too
        rec, miss = self.g.stage7_check(row(4, gh_state="MERGED"), row(5, pr=7), ks={}, wo=[], commits={})
        self.assertTrue(rec is None and any("gh_state" in m for m in miss))

    def test_existing_int_cases_decide_as_before(self):
        n = 0
        for on in (1, 2, "absent"):
            for nn in (1, 2, "absent"):
                for a in range(0, 9):
                    for b in range(0, 9):
                        o, w = row(a), row(b)
                        for r, k in ((o, on), (w, nn)):
                            if k == "absent":
                                r.pop("stage_numbering")
                            else:
                                r["stage_numbering"] = k
                        if any(r["stage"] > 6 for r in (o, w) if r.get("stage_numbering") == 2):
                            continue   # 7 and 8 are no stage under numbering 2: refused now, by design (AP3)
                        with self.subTest(on=on, nn=nn, a=a, b=b):
                            self.assertEqual(self.g.merge_gate(o, w), self.old.merge_gate(o, w))
                        n += 1
        self.assertGreater(n, 100)
        self.assertEqual(self.g.merge_gate(None, row(5)), "no")   # a row that does not exist yet
        self.assertEqual(self.g.merge_gate(row(4), {"title": "x"}), self.old.merge_gate(row(4), {"title": "x"}))   # no stage key on the new row

    def test_a_refusal_or_failed_write_keeps_the_old_row(self):
        for old_row, new_row in ((row("2"), row(5)), (row(4), row(2.0)), (row(4), row(10 ** 30)), (row(4, gh_state="MERGED"), row(5, pr=7))):
            err, before, after = self.try_write(old_row, new_row)
            self.assertIsNotNone(err)
            self.assertEqual(before, after)
        kv = FailingPut()   # an accepted gate and then a failing store: the old row stays, the store error propagates
        err, before, after = self.try_write(row(2), row(3), kv=kv)
        self.assertIsInstance(err, RuntimeError)
        self.assertEqual(before, after)

    def test_hostile_stage_and_gh_state_input_is_refused_without_a_crash(self):
        hostile = [
            (row(4), row(10 ** 5000)),
            (row(4), row({"a": {"b": [1]}})),
            (row(4), row("5\x00\x1b[31m\n\r")),
            (row(4), row(float("nan"))),
            (row(4), row(5, pr=7, gh_state=dict(pr_state="x" * 10000))),
        ]
        self.assertEqual(len(hostile), 5)
        for o, w in hostile:
            with self.subTest(new=type(w['stage']).__name__):
                err, before, after = self.try_write(o, w)
                self.assertIsInstance(err, (self.g.Stage7GateRefused, self.g.DirectWriteRefused), repr(err))
                s = str(err)
                self.assertNotIn("\n", s)
                self.assertNotIn("\x1b", s)
                self.assertLess(len(s), 400)
                self.assertEqual(before, after)
        self.assertLessEqual(len(self.g._cut("x" * 10000)), 43)

    def test_numbering_1_accepts_0_to_8_and_refuses_9_minus_1_and_huge(self):
        """AP3 numbering: under stage_numbering 1 the range is 0..8 (under 2 it is 0..6)."""
        for v in range(9):
            with self.subTest(v=v):
                self.assertIsNone(self.g.stage_problem(row(v, stage_numbering=1), row(v, stage_numbering=1)))
                self.assertNotEqual(self.g.merge_gate(row(v, stage_numbering=1), row(v, stage_numbering=1)), "invalid")
        for v in (9, -1, 10 ** 30):
            with self.subTest(bad=v):
                for o, w in ((row(v, stage_numbering=1), row(5, stage_numbering=1)), (row(4, stage_numbering=1), row(v, stage_numbering=1))):
                    self.assertEqual(self.g.merge_gate(o, w), "invalid")
                    self.assertIn("0..8", self.g.stage_problem(o, w))
        self.assertIn("0..6", self.g.stage_problem(row(7), row(7)))   # numbering 2 stops at 6

    def test_write_gate_refuses_a_non_int_or_negative_new_stage_ap8(self):
        """DoD-8: the hunk in write() sends a new stage that is no plain int (or is negative) through the stage gate; the old row is kept."""
        for v in ("5", 2.0, None, [2], -1, True):
            with self.subTest(new=v):
                err, before, after = self.try_write(row(4), row(v))
                self.assertIsInstance(err, self.g.Stage7GateRefused, repr(err))
                self.assertIn("new stage", str(err))
                self.assertEqual(before, after)
        # the old row cannot be read: refused, nothing is written
        kv = gp.ScratchKV()
        with gp.scratch(self.g):
            try:
                asyncio.run(self.g.write(self.g.GuardedKV(kv), "9001", row("5"), by="t2238", cmd="t", mode="put", log_path=self.g.LOG))
                err = None
            except Exception as e:
                err = e
        self.assertIsInstance(err, self.g.StageGateRefused, repr(err))
        self.assertIn("old row could not be read", str(err))
        self.assertEqual(kv.store, {})

    def test_pr_state_merged_by_x_is_accepted_and_upper_merged_is_refused(self):
        """Row 2238 PM order: the guard reads the first word of pr_state (open|merged|closed, lower case); 'merged by x' passes that check, 'MERGED' is refused with a named line.
        Numbering-aware as built: the same holds under stage_numbering 1 and 2. A wrong variant (exact match on 'merged') is shown red."""
        def pr_lines(g, ps, num):
            nd = row(5 if num == 2 else 7, stage_numbering=num, pr=7, gh_state=merged_gh(pr_state=ps))
            rec, miss = g.stage7_check(row(4 if num == 2 else 6, stage_numbering=num), nd, ks={}, wo=[], commits={})
            return [m for m in (miss or []) if "pr_state" in m]
        for num in (1, 2):
            with self.subTest(numbering=num):
                self.assertEqual(pr_lines(self.g, "merged by x", num), [])
                bad = pr_lines(self.g, "MERGED", num)
                self.assertEqual(len(bad), 1, bad)
                self.assertIn("not known", bad[0])
        with open(os.path.join(self.tmp, "new", "ledger_guard.py")) as fh:
            good = fh.read()
        wrong_src = good.replace('g["pr_state"].split(" ")[0] in ("open", "merged", "closed")', 'g["pr_state"] in ("open", "merged", "closed")')
        self.assertNotEqual(wrong_src, good)
        wp = os.path.join(self.tmp, "wrong", "ledger_guard.py")
        os.makedirs(os.path.dirname(wp), exist_ok=True)
        with open(wp, "w") as fh:
            fh.write(wrong_src)
        wrong, why = gp.load_guard(wp)
        self.assertTrue(wrong, why)
        self.assertEqual(len(pr_lines(wrong, "merged by x", 2)), 1)   # the wrong variant refuses it: the first assert above is red there


if __name__ == "__main__":
    unittest.main()
