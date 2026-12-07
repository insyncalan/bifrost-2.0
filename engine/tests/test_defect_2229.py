"""Row 2229 (Bifrost 2.0 defect): nothing proved that the guard refuses a stage 0 move without a CURRENT review stamp and a move into Merged (stage_numbering 2, stage 5) without evidence, and no refusal count existed.
tools/guard_refusal_proof.py wraps a scratch in-memory bucket in the guard's GuardedKV, stubs the stamp lint, points LOG and KEYLOG at a temp dir, tries the two moves, prints one REFUSED line each and a count line.
Guard used: the repo copy tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py (it defines DirectWriteRefused, GuardedKV, merge_gate; tower-ref/ledger_guard.py alone has no merge_gate) and tower-ref + ledger_guard_stage_numbering.patch applied to a temp copy.
Neither guard file is edited. Scratch buckets, temp dirs, stub lint: no KV, no network, no real log."""
import asyncio
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)
import guard_refusal_proof as gp  # noqa: E402
import guard_numbering2  # noqa: E402
from tests import derived_pins as dp  # noqa: E402

FIX = os.path.join(ROOT, "tower-patch", "fixtures", "ledger_guard.live-03-12-3c76e6df.py")
REF = os.path.join(ROOT, "tower-ref", "ledger_guard.py")
SCRIPT = os.path.join(ROOT, "tools", "guard_refusal_proof.py")


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run_main(argv, **kw):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = gp.main(argv, **kw)
    return rc, out.getvalue(), err.getvalue()


def load_guard():
    g, why = gp.load_guard(FIX)
    assert g is not None, why
    return g


class Proof(unittest.TestCase):
    def test_a_stage_0_move_without_a_stamp_is_refused(self):
        g = load_guard()
        r = gp.prove_stage0(g)
        self.assertEqual(r["verdict"], "REFUSED", r)
        self.assertEqual(r["exc"], "StageGateRefused")
        self.assertTrue(r["unchanged"])
        self.assertTrue(r["lint_called"], "the refusal must come from the stamp gate, not from something else")
        self.assertTrue(r["line"].startswith("REFUSED "), r["line"])
        self.assertIn("StageGateRefused", r["line"])
        self.assertIn(r["row"], r["line"])
        self.assertNotIn("\n", r["line"])

    def test_a_stage_5_move_without_evidence_is_refused(self):
        g = load_guard()
        r = gp.prove_stage5(g)
        self.assertEqual(r["verdict"], "REFUSED", r)
        self.assertEqual(r["exc"], "Stage7GateRefused")
        self.assertTrue(r["unchanged"])
        self.assertFalse(r["gate7"], "no gate7 field may be written")
        self.assertTrue(r["line"].startswith("REFUSED "), r["line"])
        self.assertIn("Stage7GateRefused", r["line"])
        self.assertIn("no PR on the row", r["line"], "the line names what is missing")

    def test_the_proof_prints_refused_twice_and_exits_0(self):
        rc, out, err = run_main([])
        lines = out.splitlines()
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(len(lines), 3, lines)
        self.assertTrue(lines[0].startswith("REFUSED ") and lines[1].startswith("REFUSED "))
        self.assertEqual(lines[2], "refused=2 allowed=0 not_checked=0")
        self.assertEqual(err, "")
        self.assertEqual(sum(l.startswith("REFUSED ") for l in lines), 2)

    def test_the_proof_runs_as_a_script_and_on_the_patched_tower_ref(self):
        p = subprocess.run([sys.executable, "-I", SCRIPT], capture_output=True, text=True, timeout=120)
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (0, "refused=2 allowed=0 not_checked=0"), (p.stdout, p.stderr))
        guard = os.path.join(guard_numbering2.patched_ref_dir(), "ledger_guard.py")
        rc, out, err = run_main(["--guard", guard])
        self.assertEqual((rc, out.splitlines()[-1]), (0, "refused=2 allowed=0 not_checked=0"), (out, err))

    def test_the_unpatched_tower_ref_does_not_gate_stage_5_and_the_proof_fails_closed(self):
        rc, out, err = run_main(["--guard", REF])
        self.assertNotEqual(rc, 0, out)
        self.assertNotIn("refused=2 allowed=0", out)

    def test_a_move_that_is_allowed_makes_the_proof_fail_rc_1(self):
        # controls: the same two moves with a CURRENT stamp and with full evidence are allowed and the row changes
        g = load_guard()
        c0, c5 = gp.control_stage0(g), gp.control_stage5(g)
        self.assertEqual((c0["verdict"], c5["verdict"]), ("ALLOWED", "ALLOWED"), (c0, c5))
        self.assertTrue(c0["changed"] and c5["changed"])
        self.assertEqual((c0["stage_after"], c5["stage_after"]), (1, 5))
        # a guard that lets the stage 0 move through: ALLOWED line, allowed=1, rc 1
        g2 = load_guard()
        orig = g2.write

        async def mixed(b, key, new, **kw):
            if new.get("stage") == 1:   # lets the stage 0 move through without the stamp gate
                return await g2.raw(b).update(str(key), json.dumps(dict(new, gate0={"lint": "x"})).encode(), last=kw["last"])
            return await orig(b, key, new, **kw)
        g2.write = mixed
        rc, out, err = run_main([], guard_module=g2)
        lines = out.splitlines()
        self.assertEqual(rc, 1, (out, err))
        self.assertEqual(sum(l.startswith("ALLOWED ") for l in lines), 1, lines)
        self.assertEqual(sum(l.startswith("REFUSED ") for l in lines), 1, lines)
        self.assertEqual(lines[-1], "refused=1 allowed=1 not_checked=0")

    def test_a_guard_that_lets_both_through_is_rc_1_and_a_refusal_that_changed_the_row_is_not_refused(self):
        def lax_for(g):
            async def lax(b, key, new, **kw):
                return await g.raw(b).update(str(key), json.dumps(new).encode(), last=kw["last"])
            return lax

        def refuse_after_write_for(g):
            async def w(b, key, new, **kw):
                await lax_for(g)(b, key, new, **kw)
                raise g.StageGateRefused("row %s stays at stage 0 (but the write happened)" % key)
            return w
        for mk in (lax_for, refuse_after_write_for):
            g2 = load_guard()
            g2.write = mk(g2)
            rc, out, err = run_main([], guard_module=g2)
            self.assertEqual(rc, 1, (out, err))
            self.assertNotIn("refused=2 allowed=0", out)
            self.assertFalse(any(l.startswith("REFUSED stage0") for l in out.splitlines()), out)
            self.assertTrue(any(l.startswith("ALLOWED stage0_to_1") for l in out.splitlines()), out)

    def test_a_control_that_is_refused_is_not_checked_rc_2(self):
        g = load_guard()
        orig = g.write

        async def refuse_all(b, key, new, **kw):
            if kw.get("by") == gp.CONTROL_BY:
                raise g.StageGateRefused("controls refused")
            return await orig(b, key, new, **kw)
        g.write = refuse_all
        rc, out, err = run_main([], guard_module=g)
        self.assertEqual(rc, 2, (out, err))
        self.assertIn("NOT CHECKED", out)
        self.assertNotIn("not_checked=0", out.splitlines()[-1])

    def test_the_proof_uses_a_scratch_bucket_and_real_logs_are_untouched(self):
        src = open(SCRIPT, encoding="utf-8").read()
        for bad in ("import nats", "from nats", "nats.connect", "ITEMS", "ledger-fixes", "ledger-keys", "subprocess", "urlopen", "requests", "socket"):
            self.assertNotIn(bad, src, bad)
        g = load_guard()
        log0, key0, lp0 = g.LOG, g.KEYLOG, g.stage0_lint
        seen = []
        orig = g.write

        async def spy(b, key, new, **kw):
            seen.append((g.LOG, g.KEYLOG, kw.get("log_path"), type(b).__name__))
            return await orig(b, key, new, **kw)
        g.write = spy
        rc, out, err = run_main([], guard_module=g)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(seen)
        for lg, kl, lpath, bt in seen:
            self.assertNotEqual(lg, log0)
            self.assertNotEqual(kl, key0)
            self.assertTrue(lpath is None or lpath != log0)
            self.assertEqual(bt, "GuardedKV")
            self.assertFalse(os.path.exists(os.path.dirname(lg)), "the scratch log dir is removed after the run")
        self.assertEqual((g.LOG, g.KEYLOG, g.stage0_lint), (log0, key0, lp0), "the paths and the lint are restored")
        # a real run with HOME pointed at an empty dir: nothing is created there
        home = tempfile.mkdtemp()
        try:
            env = dict(os.environ, HOME=home)
            p = subprocess.run([sys.executable, "-I", SCRIPT], capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(p.returncode, 0, (p.stdout, p.stderr))
            self.assertEqual(os.listdir(home), [])
        finally:
            shutil.rmtree(home, ignore_errors=True)

    def test_a_scratch_bucket_that_cannot_be_made_is_not_checked_rc_2(self):
        def boom():
            raise RuntimeError("no bucket")
        rc, out, err = run_main([], bucket_factory=boom)
        self.assertEqual(rc, 2, (out, err))
        self.assertIn("NOT CHECKED", out)
        self.assertNotIn("REFUSED", out)
        self.assertEqual(out.splitlines()[-1], "refused=0 allowed=0 not_checked=2")

    def test_a_guard_that_cannot_be_imported_is_not_checked_rc_2(self):
        d = tempfile.mkdtemp()
        try:
            bad = os.path.join(d, "bad.py")
            open(bad, "w").write("raise SystemExit(3)\n")
            nogate = os.path.join(d, "nogate.py")
            open(nogate, "w").write("class DirectWriteRefused(Exception): pass\n")
            for guard in (bad, os.path.join(d, "missing.py"), nogate, d):
                rc, out, err = run_main(["--guard", guard])
                self.assertEqual(rc, 2, (guard, out, err))
                self.assertIn("NOT CHECKED", out)
                self.assertNotIn("REFUSED", out)
                self.assertNotIn("Traceback", out + err)
                self.assertEqual(out.splitlines()[-1], "refused=0 allowed=0 not_checked=2")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_the_guard_file_is_not_edited(self):
        before = (sha(FIX), sha(REF))
        pyc = [os.path.join(os.path.dirname(p), "__pycache__") for p in (FIX, REF)]
        pyc_before = [os.path.exists(p) for p in pyc]
        rc, out, err = run_main([])
        rc2, out2, err2 = run_main(["--guard", REF])
        self.assertEqual(sha(FIX), before[0])
        self.assertEqual(sha(REF), before[1])
        self.assertEqual(sha(FIX), dp.frozen_sha("tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py"))
        self.assertEqual([os.path.exists(p) for p in pyc], pyc_before, "no bytecode cache is written next to a guard file")
        src = open(SCRIPT, encoding="utf-8").read()
        self.assertNotIn("shutil.copy", src)
        self.assertNotIn("open(guard", src)

    def test_hostile_rows_are_refused_or_not_checked_without_a_crash(self):
        cases = [["--row", "abc"], ["--row", "12 3"], ["--row", ""], ["--row", "١٢٣"],
                 ["--old-stage-json", "true"], ["--old-stage-json", '"0"'], ["--old-stage-json", "null"], ["--old-stage-json", "[0]"], ["--old-stage-json", "not json"],
                 ["--missing-old-row"]]
        for argv in cases:
            with self.subTest(argv=argv):
                rc, out, err = run_main(argv)
                self.assertEqual(rc, 2, (out, err))
                self.assertNotIn("Traceback", out + err)
                self.assertNotIn("ALLOWED", out)
                self.assertNotIn("PASS", out.upper().replace("NOT CHECKED", ""))
                self.assertIn("NOT CHECKED", out)
                self.assertEqual(out.splitlines()[-1], "refused=0 allowed=0 not_checked=2", out)
        # the guard itself skips its gates for a key that is not a digit string: the proof must never run that move
        g = load_guard()
        r = gp.prove_stage0(g, key="abc")
        self.assertEqual(r["verdict"], "NOT CHECKED")
        for st in (True, False, "0", None, 0.0, [0]):
            r = gp.prove_stage0(g, old_stage=st)
            self.assertEqual(r["verdict"], "NOT CHECKED", (st, r))
        r = gp.prove_stage5(g, missing_old=True)
        self.assertEqual(r["verdict"], "NOT CHECKED")
        # a non-str argv is not a crash either
        rc, out, err = run_main(["--row"])
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", out + err)

    def test_a_failed_output_write_keeps_the_old_file(self):
        d = tempfile.mkdtemp()
        try:
            out_f = os.path.join(d, "proof.txt")
            old = b"OLD proof output\n\xff\x00 bytes"
            open(out_f, "wb").write(old)
            # 1: the replace fails
            real = os.replace

            def bad(*a, **k):
                raise OSError("disk says no")
            os.replace = bad
            try:
                rc, out, err = run_main(["--out", out_f])
            finally:
                os.replace = real
            self.assertEqual(rc, 2, (out, err))
            self.assertEqual(open(out_f, "rb").read(), old)
            self.assertEqual(os.listdir(d), ["proof.txt"], "no temp file is left behind")
            self.assertIn("NOT CHECKED", err)
            # 2: a read-only dir
            ro = os.path.join(d, "ro")
            os.mkdir(ro)
            f2 = os.path.join(ro, "proof.txt")
            open(f2, "wb").write(old)
            os.chmod(ro, stat.S_IRUSR | stat.S_IXUSR)
            try:
                rc, out, err = run_main(["--out", f2])
                writable = os.access(ro, os.W_OK)
            finally:
                os.chmod(ro, stat.S_IRWXU)
            self.assertEqual(open(f2, "rb").read() == old, not writable or rc == 2)
            if not writable:
                self.assertEqual(rc, 2)
            # 3: the parent is a file
            rc, out, err = run_main(["--out", os.path.join(out_f, "x.txt")])
            self.assertEqual(rc, 2)
            self.assertEqual(open(out_f, "rb").read(), old)
            # and a good write replaces the file with the three lines
            rc, out, err = run_main(["--out", out_f])
            self.assertEqual(rc, 0, (out, err))
            self.assertEqual(open(out_f).read(), out)
            self.assertEqual(os.listdir(d), ["proof.txt", "ro"])
        finally:
            os.chmod(os.path.join(d, "ro"), stat.S_IRWXU) if os.path.isdir(os.path.join(d, "ro")) else None
            shutil.rmtree(d, ignore_errors=True)

    def test_the_scratch_log_is_removed_after_the_run(self):
        made = []
        real = tempfile.mkdtemp

        def spy(*a, **k):
            p = real(*a, **k)
            made.append(p)
            return p
        tempfile.mkdtemp = spy
        try:
            rc, out, err = run_main([])
        finally:
            tempfile.mkdtemp = real
        self.assertEqual(rc, 0)
        self.assertTrue(made)
        for p in made:
            self.assertFalse(os.path.exists(p), p)


if __name__ == "__main__":
    unittest.main()
