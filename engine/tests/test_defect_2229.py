"""Row 2229 (Bifrost 2.0 defect): tools/guard_refusal_proof.py proves, on a scratch in-memory bucket wrapped in GuardedKV with temp logs, that the guard refuses a stage 0 move without a CURRENT stamp and a move into Merged (stage 5, stage_numbering 2) without evidence, and prints a count line.
The guard is the tower-ref copy with the two stage-numbering patches applied in a temp dir (nothing in tower-ref is edited). Fixtures only: no real KV, no nats, no real ledger-fixes.log."""
import contextlib
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TOOL = os.path.join(ROOT, "tools", "guard_refusal_proof.py")
GUARD = os.path.join(ROOT, "tower-ref", "ledger_guard.py")
sys.path.insert(0, os.path.join(ROOT, "tools"))


def tool():
    import guard_refusal_proof
    return guard_refusal_proof


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run_cli(*args):
    p = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, p.stderr


class Proof(unittest.TestCase):
    def test_a_stage_0_move_without_a_stamp_is_refused(self):
        r = tool().run_proof()
        a = [x for x in r["attempts"] if x["kind"] == "stage0"][0]
        self.assertEqual(a["result"], "REFUSED")
        self.assertEqual(a["exc"], "StageGateRefused")
        self.assertTrue(a["unchanged"])
        self.assertTrue(a["line"].startswith("REFUSED"))
        self.assertIn("StageGateRefused", a["line"])
        self.assertIn("row 9001", a["line"])

    def test_a_stage_5_move_without_evidence_is_refused(self):
        r = tool().run_proof()
        a = [x for x in r["attempts"] if x["kind"] == "stage5"][0]
        self.assertEqual(a["result"], "REFUSED")
        self.assertEqual(a["exc"], "Stage7GateRefused")
        self.assertTrue(a["unchanged"])
        self.assertFalse(a["gate7"])
        self.assertTrue(a["line"].startswith("REFUSED"))
        self.assertIn("missing", a["line"])

    def test_the_proof_prints_refused_twice_and_exits_0(self):
        rc, out, err = run_cli()
        lines = out.splitlines()
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(lines), 3, out)
        self.assertTrue(lines[0].startswith("REFUSED") and lines[1].startswith("REFUSED"))
        self.assertEqual(lines[2], "refused=2 allowed=0 not_checked=0")
        self.assertEqual(err, "")

    def test_a_move_that_is_allowed_makes_the_proof_fail_rc_1(self):
        T = tool()
        c = T.run_proof(controls=True)
        self.assertEqual([x["result"] for x in c["controls"]], ["ALLOWED", "ALLOWED"])
        self.assertTrue(all(x["changed"] for x in c["controls"]))
        self.assertEqual(c["rc"], 0)
        r = T.run_proof(lint=lambda row: (True, ""))   # a guard stub that lets the stage 0 move through
        self.assertEqual(r["counts"], dict(refused=1, allowed=1, not_checked=0))
        self.assertEqual(r["rc"], 1)
        self.assertTrue(any(l.startswith("ALLOWED") for l in r["lines"]))
        self.assertEqual(r["lines"][-1], "refused=1 allowed=1 not_checked=0")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = T.main(["--controls"])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().count("CONTROL"), 2)

    def test_the_proof_uses_a_scratch_bucket_and_real_logs_are_untouched(self):
        T = tool()
        G = T.load_guard()
        before = (G.LOG, G.KEYLOG)
        r = T.run_proof()
        self.assertEqual((G.LOG, G.KEYLOG), before)    # restored after the run
        self.assertEqual(r["restored"], True)
        self.assertNotEqual(os.path.dirname(r["log_used"]), os.path.dirname(before[0]))
        self.assertFalse(os.path.exists(os.path.dirname(r["log_used"])))   # scratch dir removed
        home_log = os.path.expanduser("~/wo/state/ledger-fixes.log")
        m0 = os.path.getmtime(home_log) if os.path.exists(home_log) else None
        run_cli()
        self.assertEqual(os.path.getmtime(home_log) if os.path.exists(home_log) else None, m0)
        with open(TOOL) as f:
            src = f.read()
        code = src.split('"""', 2)[2]     # the code, not the module docstring
        for bad in ("nats", "ITEMS", "connect(", "expanduser", "\"gh\""):
            self.assertNotIn(bad, code)
        with mock.patch("tempfile.mkdtemp", side_effect=OSError("no tmp")):
            n = T.run_proof()
        self.assertEqual(n["rc"], 2)
        self.assertTrue(n["lines"][0].startswith("NOT CHECKED"))

    def test_the_guard_file_is_not_edited(self):
        h = sha(GUARD)
        rc, out, err = run_cli()
        self.assertEqual(rc, 0, err)
        self.assertEqual(sha(GUARD), h)
        g = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "origin/main...HEAD"], capture_output=True, text=True).stdout.split()
        self.assertNotIn("tower-ref/ledger_guard.py", g)
        self.assertTrue(set(g) <= {"tools/guard_refusal_proof.py", "engine/tests/test_defect_2229.py"}, g)

    def test_hostile_rows_are_refused_or_not_checked_without_a_crash(self):
        T = tool()
        good = dict(stage=0, stage_numbering=2, row=1)
        cases = [
            dict(kind="stage0", key="abc", old=good, new_stage=1),
            dict(kind="stage0", key="9001", old=dict(good, stage=True), new_stage=1),
            dict(kind="stage0", key="9001", old=dict(good, stage="0"), new_stage=1),
            dict(kind="stage0", key="9001", old=dict(good, stage=None), new_stage=1),
            dict(kind="stage0", key="9001", old=None, new_stage=1),
        ]
        for c in cases:
            r = T.run_proof(cases=[c])
            self.assertEqual(r["counts"], dict(refused=0, allowed=0, not_checked=1), c)
            self.assertEqual(r["rc"], 2, c)
            self.assertTrue(r["lines"][0].startswith("NOT CHECKED") and "reason" in r["lines"][0], r["lines"])
        r = T.run_proof(cases=cases)
        self.assertEqual(r["counts"], dict(refused=0, allowed=0, not_checked=5))
        self.assertEqual(r["rc"], 2)

    def test_a_failed_output_write_keeps_the_old_file(self):
        T = tool()
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "proof.txt")
            with open(out, "wb") as f:
                f.write(b"old output\n")
            os.chmod(d, 0o555)
            try:
                if os.geteuid() == 0:
                    with mock.patch("os.replace", side_effect=OSError("read-only")):
                        rc = T.main(["--out", out])
                else:
                    rc = T.main(["--out", out])
            finally:
                os.chmod(d, 0o755)
            self.assertEqual(rc, 2)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"old output\n")
            self.assertEqual(os.listdir(d), ["proof.txt"])
            rc = T.main(["--out", out])
            self.assertEqual(rc, 0)
            self.assertTrue(open(out).read().startswith("REFUSED"))


if __name__ == "__main__":
    unittest.main()
