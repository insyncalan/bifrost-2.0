"""Row 2298 (Bifrost 2.0 defect): the ledger guard must refuse a move to Merged (stage 5) or Released (stage 6) under stage_numbering 2 unless the row has a PR that is merged.
No disposition (shipped, not-planned, not_planned, duplicate, superseded) replaces the PR at stage 5 or 6. Closing a row as not-planned, duplicate or superseded stays as today (stage 0 gate), not in this row.
The guard file is tower-owned: the change is tower-patch/ledger_guard_stage5_pr_required_2298.patch, applied here to a temp copy of the repo fixture
tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py (neither file in the repo is edited). Scratch bucket, temp dirs, no KV, no network."""
import asyncio
import copy
import json
import os
import re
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
PATCH = os.path.join(ROOT, "tower-patch", "ledger_guard_stage5_pr_required_2298.patch")
HEAD, H8 = "a" * 40, "a" * 8
TEXT = "link a merged PR first (ledger.setpr)"
KINDS = ("shipped", "not-planned", "not_planned", "duplicate", "superseded")   # NOPLAN in the guard: the 4 kinds, not-planned in both spellings


def row(stage, n=7, **kw):
    r = dict(row=n, stage=stage, stage_numbering=2, owner="Scratch-owner", title="scratch row")
    r.update(kw)
    return r


def gh(**kw):
    g = dict(pr=7, pr_state="merged", merged_at="t", head_sha=HEAD, merge_sha="b" * 40, checks={"runs": [["Tests passed", "success", 1], ["Scan", "success", 1]]})
    g.update(kw)
    return g


def disp(kind):
    return dict(kind=kind, reason="stated reason")


class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        base = os.path.join(c.tmp, "base", "ledger_guard.py")
        new = os.path.join(c.tmp, "new", "ledger_guard.py")
        for p in (base, new):
            os.makedirs(os.path.dirname(p))
            shutil.copy(FIX, p)
        c.patched = os.path.exists(PATCH)
        if c.patched:   # tests-first: without the patch file the new copy stays the fixture and the tests fail on their asserts
            subprocess.run(["patch", "-s", new, PATCH], check=True)
        c.old, why = gp.load_guard(base)
        assert c.old, why
        c.g, why = gp.load_guard(new)
        assert c.g, why

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def try_write(self, old_row, new_row, key="7", g=None, donecheck=False, keeper_read=False, log_path=True):
        """-> (exception or None, bucket before, bucket after, the guard log text). Scratch paths for the run only."""
        g = g or self.g
        kv = gp.ScratchKV()
        asyncio.run(gp.ScratchKV.put(kv, key, json.dumps(old_row).encode()))
        before = dict(kv.store)
        err, log = None, ""
        with gp.scratch(g):
            g.stage0_lint = lambda r: (True, "")
            os.makedirs(os.path.dirname(g.KEEPER_STATE), exist_ok=True)
            reads = {"1": [[7, H8, "APPROVE"]]} if keeper_read else {}
            with open(g.KEEPER_STATE, "w") as f:
                json.dump({"reads": {"by_cid": reads}, "closed_prs": {}}, f)
            dcdir = os.path.join(os.path.dirname(g.KEEPER_STATE), "donechecks")
            saved = getattr(g, "DONECHECK_DIR", None)
            if donecheck:
                os.makedirs(dcdir)
                with open(os.path.join(dcdir, "%s.md" % new_row.get("row")), "w") as f:
                    f.write("APPROVE-DONECHECK %s by Romanoff\n" % H8)
                g.DONECHECK_DIR = dcdir
            try:
                asyncio.run(g.write(g.GuardedKV(kv), key, new_row, by="t2298", cmd="correct", mode="update", last=before[key][1], log_path=g.LOG if log_path else None))
            except Exception as e:
                err = e
            finally:
                if saved is not None:
                    g.DONECHECK_DIR = saved
            try:
                with open(g.LOG) as f:
                    log = f.read()
            except OSError:
                log = ""
        return err, before, dict(kv.store), log

    def refused(self, old_row, new_row, key="7", **kw):
        target = new_row["stage"]
        err, before, after, log = self.try_write(old_row, new_row, key=key, **kw)
        self.assertIsInstance(err, self.g.Stage7GateRefused, repr(err))
        self.assertIn("row %s" % key, str(err))
        self.assertIn(TEXT, str(err))
        self.assertIn("row %s: %s, stage %s" % (key, TEXT, target), str(err))   # Romanoff 17:50: the exact form, row and target stage
        self.assertIsInstance(err, self.g.StageGateRefused)   # dume_consumer writes this text into its 'failed' audit line
        self.assertEqual(before, after)   # the old row is kept byte for byte
        return str(err), log

    def test_patch_file_exists_and_applies_with_p1(self):
        self.assertTrue(os.path.exists(PATCH), "tower-patch/ledger_guard_stage5_pr_required_2298.patch is missing")
        d = tempfile.mkdtemp()
        try:
            shutil.copy(FIX, os.path.join(d, "ledger_guard.py"))
            r = subprocess.run(["patch", "-p1", "--dry-run", "-i", PATCH], cwd=d, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_ap1_correct_to_5_with_pr_null_and_disposition_shipped_is_refused(self):
        msg, _ = self.refused(row(4), row(5, disposition=disp("shipped")))
        self.assertIn("row 7: " + TEXT + ", stage 5", msg)
        self.assertEqual(self.old.stage7_check(row(4), row(5, disposition=disp("shipped")), ks={}, wo=[], commits={})[1], [])   # the gap: the unpatched gate lets it through with no missing item

    def test_ap1_every_disposition_kind_is_refused_at_stage_5_and_6_with_pr_null(self):
        n = 0
        for kind in KINDS:
            for target in (5, 6):
                with self.subTest(kind=kind, target=target):
                    self.refused(row(4), row(target, disposition=disp(kind)))
                    self.refused(row(4, disposition=disp(kind)), row(target))   # the disposition already on the stored row
                    n += 1
        self.assertEqual(n, 10)

    def test_ap1_every_disposition_kind_is_refused_at_stage_5_and_6_with_an_unmerged_pr(self):
        n = 0
        for kind in KINDS:
            for target in (5, 6):
                for state in ("open", "closed", None):
                    with self.subTest(kind=kind, target=target, state=state):
                        g = gh(pr_state=state, merged_at=None) if state else {}
                        self.refused(row(4), row(target, pr=7, disposition=disp(kind), gh_state=g))
                        n += 1
        self.assertEqual(n, 30)

    def test_ap2_correct_to_5_with_open_pr_is_refused(self):
        msg, _ = self.refused(row(4), row(5, pr=7, gh_state=gh(pr_state="open", merged_at=None)))
        self.assertIn("PR 7 is not merged", msg)

    def test_ap3_correct_to_5_with_merged_pr_and_donecheck_passes(self):
        err, before, after, log = self.try_write(row(4), row(5, pr=7, gh_state=gh()), donecheck=True)
        self.assertIsNone(err, repr(err))
        self.assertEqual(json.loads(after["7"][0])["stage"], 5)
        self.assertNotIn("REFUSED", log)   # 0 refusals
        err, before, after, log = self.try_write(row(4), row(6, pr=7, gh_state=gh()), keeper_read=True)   # the keeper-read path passes as before
        self.assertIsNone(err, repr(err))
        self.assertEqual(json.loads(after["7"][0])["stage"], 6)

    def test_other_moves_decide_as_before(self):
        for o, w in ((row(2), row(3)), (row(4), row(4)), (row(5), row(6)), (row(4, stage_numbering=1), row(5, stage_numbering=1))):
            err, before, after, log = self.try_write(o, w)
            self.assertIsNone(err, repr(err))
            self.assertEqual(log.count("REFUSED"), 0)
        # numbering 1 stage 7 with a disposition: the second gap (numbering 1), not changed here
        r = self.g.stage7_check(row(6, stage_numbering=1), row(7, stage_numbering=1, disposition=disp("shipped")), ks={}, wo=[], commits={})
        self.assertEqual(r[1], [])

    def test_ap4_each_refusal_is_one_line_in_the_guard_own_log(self):
        err, before, after, log = self.try_write(row(4), row(5, disposition=disp("shipped")))
        self.assertIsInstance(err, self.g.Stage7GateRefused)
        lines = [l for l in log.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, log)
        for w in ("row 7", "stage 5", "REFUSED", TEXT + ", stage 5", "correct", "by t2298"):
            self.assertIn(w, lines[0])
        self.assertNotRegex(lines[0], r"rev \S*\s*$")   # no 'rev N' ending
        self.assertNotIn("APPLIED", lines[0])
        self.assertEqual(len(lines[0].split("\t")), len(self.g.line("7", "c", "b", "d", "r", 1).split("\t")) - 1)   # the guard's line() layout, without the rev field
        err, before, after, log = self.try_write(row(4), row(6, pr=7, gh_state=gh(pr_state="open", merged_at=None)))
        lines = [l for l in log.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, log)
        self.assertIn("stage 6", lines[0])
        # an allowed write adds the usual APPLIED line (with its rev), no REFUSED line
        err, before, after, log = self.try_write(row(2), row(3))
        self.assertIsNone(err)
        self.assertNotIn("REFUSED", log)

    def test_ap4_the_log_line_is_no_ledger_revision_for_the_audit(self):
        with gp.scratch(self.g):
            self.g.log_stage_refusal("7", row(5), ["x"], "t2298", "correct")
            self.assertEqual(self.g.logged(), set())
            with open(self.g.LOG) as f:
                self.assertEqual(len(f.read().splitlines()), 1)

    def test_ap4_a_log_that_cannot_be_written_never_fails_the_refusal(self):
        with gp.scratch(self.g):
            bad = os.path.join(os.path.dirname(self.g.LOG), "file")
            os.makedirs(os.path.dirname(bad))
            open(bad, "w").close()
            self.assertIsNone(self.g.log_stage_refusal("7", row(5), ["x"], "t", "c", log_path=os.path.join(bad, "sub", "x.log")))   # a path below a plain file: no raise
            self.assertIsNone(self.g.log_stage_refusal("7", None, None, None, None))   # hostile arguments: no raise
        err, before, after, log = self.try_write(row(4), row(5, disposition=disp("shipped")), log_path=False)   # no log path given: the refusal is still the gate's own
        self.assertIsInstance(err, self.g.Stage7GateRefused)

    def test_ap5_stage5_rows_without_pr_lists_exactly_the_four_and_writes_nothing(self):
        four = [row(5, n, disposition=disp("shipped")) for n in (1424, 1454, 1662, 1901)]
        controls = [row(5, 1788, pr=2653, gh_state=gh(pr=2653)), row(4, 1800), row(5, 1801, gh_state=gh(pr=77)), row(6, 1802, pr=9, gh_state=gh(pr=9)), row(5, 1803, stage_numbering=1)]
        rows = [controls[0], four[0], controls[1], four[1], four[2], controls[2], four[3], controls[3], controls[4]]
        snap = copy.deepcopy(rows)
        kv = gp.ScratchKV()
        asyncio.run(gp.ScratchKV.put(kv, "1", b"{}"))
        kv_before = dict(kv.store)
        out = self.g.stage5_rows_without_pr(rows)
        self.assertEqual(out, [1424, 1454, 1662, 1901])
        self.assertEqual(rows, snap)   # 0 writes: the argument is unchanged
        self.assertEqual(kv.store, kv_before)
        self.assertEqual(self.g.stage5_rows_without_pr(rows), out)   # same answer twice
        self.assertEqual(self.g.stage5_rows_without_pr([]), [])
        self.assertEqual(self.g.stage5_rows_without_pr(None), [])
        self.assertEqual(self.g.stage5_rows_without_pr(["x", None, 3, row(5, True), row(True)]), [])   # not rows: not listed, no raise


if __name__ == "__main__":
    unittest.main()
