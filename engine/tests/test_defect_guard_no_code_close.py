"""Row 2408 (Bifrost Defect): ledger_guard refused every move of a no-code row to Merged or Released ("link a merged PR first", row 2298), so the no-code close route of row 2392 could never work live.
Rulings (Romanoff 22-12 02:26): the marker is the ledger ROW field `no_code: true` (the guard reads only that field, never a label or a file); a no-code row passes the stage-5 check with NO pr only when the file
state/donechecks-23-11/<row>.md holds the line `APPROVE-DONECHECK nocode by Romanoff` (the literal word nocode, only the name Romanoff, none of the Cap / Wanda / waived-row exceptions); setting or changing the field on a stored row at stage 4 or higher is refused.
The guard file is tower-owned: the change is tower-patch/ledger_guard_no_code_close.patch, applied here to a temp copy of tower-patch/fixtures/ledger_guard.live-961cb75b.py (neither repo file is edited by the tests). Scratch bucket, temp dirs, no KV, no network."""
import asyncio
import glob
import hashlib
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

FIXDIR = os.path.join(ROOT, "tower-patch", "fixtures")
BASE = os.path.join(FIXDIR, "ledger_guard.live-961cb75b.py")
PATCH = os.path.join(ROOT, "tower-patch", "ledger_guard_no_code_close.patch")
TEXT = "link a merged PR first (ledger.setpr)"
LINE = "APPROVE-DONECHECK nocode by Romanoff"


def row(stage, n=7, **kw):
    r = dict(row=n, stage=stage, stage_numbering=2, owner="Scratch-owner", title="scratch row")
    r.update(kw)
    return r


class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp()
        old = os.path.join(c.tmp, "base", "ledger_guard.py")
        new = os.path.join(c.tmp, "new", "ledger_guard.py")
        for p in (old, new):
            os.makedirs(os.path.dirname(p))
            shutil.copy(BASE, p)
        if os.path.exists(PATCH):      # tests first: without the patch file the new copy stays the fixture and the tests fail on their asserts
            subprocess.run(["patch", "-s", new, PATCH], check=True)
        c.new_text = open(new).read()
        c.old, why = gp.load_guard(old)
        assert c.old, why
        c.g, why = gp.load_guard(new)
        assert c.g, why

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.tmp, ignore_errors=True)

    def try_write(self, old_row, new_row, key="7", line=LINE, files=None, release=None):
        """-> (exception or None, bucket before, bucket after). `line` is the text of the row's done-check file (None = no file); `files` {row: text} adds other files."""
        g = self.g
        kv = gp.ScratchKV()
        asyncio.run(gp.ScratchKV.put(kv, key, json.dumps(old_row).encode()))
        before = dict(kv.store)
        err = None
        with gp.scratch(g):
            g.stage0_lint = lambda r: (True, "")
            os.makedirs(os.path.dirname(g.KEEPER_STATE), exist_ok=True)
            with open(g.KEEPER_STATE, "w") as f:
                json.dump({"reads": {"by_cid": {}}, "closed_prs": {}}, f)
            dcdir = os.path.join(os.path.dirname(g.KEEPER_STATE), "donechecks")
            os.makedirs(dcdir)
            texts = dict(files or {})
            if line is not None:
                texts.setdefault(key, line + "\n")
            for k, t in texts.items():
                with open(os.path.join(dcdir, "%s.md" % k), "w") as f:
                    f.write(t)
            saved = g.DONECHECK_DIR
            g.DONECHECK_DIR = dcdir
            try:
                asyncio.run(g.write(g.GuardedKV(kv), key, new_row, by="t2408", cmd="correct", mode="update", last=before[key][1], log_path=g.LOG))
            except Exception as e:
                err = e
            finally:
                g.DONECHECK_DIR = saved
        return err, before, dict(kv.store)

    def passes(self, old_row, new_row, **kw):
        err, before, after = self.try_write(old_row, new_row, **kw)
        self.assertIsNone(err, repr(err))
        self.assertNotEqual(before, after)
        return json.loads(after[kw.get("key", "7")][0])

    def refused(self, old_row, new_row, text=TEXT, **kw):
        err, before, after = self.try_write(old_row, new_row, **kw)
        self.assertIsInstance(err, self.g.StageGateRefused, repr(err))
        self.assertIn(text, str(err))
        self.assertEqual(before, after)      # the old row is kept byte for byte
        return str(err)

    def test_the_patch_file_exists_applies_with_p1_and_the_patched_fixture_is_in_the_repo(self):
        self.assertTrue(os.path.exists(PATCH), "tower-patch/ledger_guard_no_code_close.patch is missing")
        d = tempfile.mkdtemp()
        try:
            shutil.copy(BASE, os.path.join(d, "ledger_guard.py"))
            r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=d, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            want = open(os.path.join(d, "ledger_guard.py"), "rb").read()
        finally:
            shutil.rmtree(d, ignore_errors=True)
        sha8 = hashlib.sha256(want).hexdigest()[:8]
        fx = os.path.join(FIXDIR, "ledger_guard.live-%s.py" % sha8)
        self.assertTrue(os.path.exists(fx), "the patched file is not in the repo as %s" % fx)
        self.assertEqual(open(fx, "rb").read(), want)

    def test_a_no_code_row_with_a_signed_donecheck_passes(self):      # AP1
        for target in (5, 6):
            with self.subTest(target=target):
                new = self.passes(row(4, no_code=True), row(target, no_code=True))
                self.assertEqual(new["stage"], target)
                self.assertEqual(new["gate7"]["kind"], "no-code done-check")
                self.assertEqual(new["gate7"]["signer"], "Romanoff")
        self.assertEqual(self.old.stage7_check(row(4, no_code=True), row(5, no_code=True), ks={}, wo=[], commits={})[1], [self.old.MERGED_PR_FIRST % (7, 5)])      # the gap: the unpatched gate refuses it

    def test_marker_alone_or_donecheck_alone_is_refused(self):      # AP2
        self.refused(row(4, no_code=True), row(5, no_code=True), line=None)      # marker, no file
        self.refused(row(4), row(5), line=LINE)      # file, no marker
        self.refused(row(4, no_code=True), row(5, no_code=True), line="APPROVE-DONECHECK deadbeef by Romanoff")      # another word than nocode
        self.refused(row(4, no_code=True), row(5, no_code=True), line="APPROVE-DONECHECK nocode by Romanoff and more")
        self.refused(row(4, no_code=True), row(5, no_code=True), line="APPROVE-DONECHECK NOCODE by Romanoff")
        self.refused(row(4, no_code=True), row(5, no_code=True), files={"8": LINE + "\n"}, line=None)      # the file of another row
        for bad in ("true", 1, "yes", False, None):      # only the JSON true is a marker
            with self.subTest(marker=bad):
                self.refused(row(4, no_code=bad), row(5, no_code=bad))

    def test_only_romanoff_signs_a_no_code_close(self):      # AP3
        for who in ("Cap", "Wanda", "Hawkeye", "romanoff"):
            with self.subTest(who=who):
                self.refused(row(4, no_code=True), row(5, no_code=True), line="APPROVE-DONECHECK nocode by %s" % who)
        for n, extra in ((1678, {}), (2296, {}), (2349, {}), (7, {"release": "1.3"})):      # the Cap named rows, the Wanda row, a waived row and a release 1.3 row: none of the exceptions reaches a no-code row
            with self.subTest(row=n):
                self.refused(row(4, n=n, no_code=True, **extra), row(5, n=n, no_code=True, **extra), key=str(n), line="APPROVE-DONECHECK nocode by Cap" if n != 2349 else None)

    def test_other_rows_behave_as_before(self):      # AP4
        self.refused(row(4), row(5, disposition=dict(kind="shipped", reason="r")), line=None)      # no PR, no marker: the old text
        self.refused(row(4, no_code=True, pr=5), row(5, no_code=True, pr=5), text="is not merged", line=LINE)      # a PR on the row: the PR path, not the exemption
        old_m = self.old.stage7_check(row(4), row(5), ks={}, wo=[], commits={}, key="7")[1]
        new_m = self.g.stage7_check(row(4), row(5), ks={}, wo=[], commits={}, key="7")[1]
        self.assertEqual(old_m, new_m)      # the same missing list for a row with no marker

    def test_a_hand_set_marker_is_refused(self):      # AP5
        self.refused(row(4), row(5, no_code=True), text="no_code")      # set in the same write that closes the row
        self.refused(row(4), row(4, no_code=True), text="no_code")      # set on a row at stage 4
        self.refused(row(5, no_code=True), row(5), text="no_code")      # removed at stage 5
        self.refused(row(4, no_code=True), row(4, no_code="true"), text="no_code")      # changed
        self.passes(row(2), row(3, no_code=True), line=None)      # the #2392 route sets it at its 2 to 3 move: allowed below stage 4
        self.passes(row(4, no_code=True), row(4, no_code=True, title="renamed"), line=None)      # an unchanged marker at stage 4 or higher is no change


if __name__ == "__main__":
    unittest.main()
