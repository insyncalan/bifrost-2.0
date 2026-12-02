"""Row 1977 (V1 gap P-jobs-c3, part without intervals): sweep_tick, board_tick, ready_fix_tick and auto_stamp_tick write ONE heartbeat per run (result ok or fail only).
The JOBS entries (AP3) wait for the cron intervals from Jarvis: no entry is guessed here.
Nothing here writes the live KV, the live ledger or GitHub: the tools run only with --help (ok) or a bad flag (exit 2, fail), in a temp folder."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HONESTY = TOOLS / "honesty_check.py"
FOUR = ("sweep_tick", "board_tick", "ready_fix_tick", "auto_stamp_tick")
METHODS = (
    "test_each_tool_writes_one_beat_per_run",
    "test_an_unwritable_beat_file_is_not_checked_not_a_traceback",
    "test_the_result_field_stays_ok_or_fail",
    "test_honesty_check_passes_on_the_branch",
)


BAD = ["--no-such-flag-1977"]      # every tool refuses it with a non-zero exit (1 or 2): a fail beat


def ok_args(job, d):
    """Arguments of a run that does no network and no write and ends with exit 0."""
    if job in ("sweep_tick", "board_tick"):
        return ["--state-dir", d, "--print-cron"]
    if job == "auto_stamp_tick":
        facts = os.path.join(d, "facts.json")
        with open(facts, "w") as f:
            f.write("[]")
        return ["--facts", facts]
    return ["--help"]


def run_tool(job, args, beats):
    env = dict(os.environ)
    env["BIFROST_HEARTBEATS"] = beats
    return subprocess.run([sys.executable, str(TOOLS / (job + ".py"))] + args, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)


def rows(path):
    with open(path) as f:
        return [json.loads(x) for x in f if x.strip()]


class Beats(unittest.TestCase):
    def test_each_tool_writes_one_beat_per_run(self):
        for job in FOUR:
            for ok, result in ((True, "ok"), (False, "fail")):
                with tempfile.TemporaryDirectory() as d:
                    path = os.path.join(d, "beats.jsonl")
                    args = ok_args(job, d) if ok else BAD
                    p = run_tool(job, args, path)
                    self.assertEqual(p.returncode == 0, ok, (job, args, p.stdout, p.stderr))
                    got = rows(path)
                    self.assertEqual([(r["job"], r["result"]) for r in got], [(job, result)], (job, args))
                    self.assertIsInstance(got[0]["ts"], int)

    def test_an_unwritable_beat_file_is_not_checked_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            for job in FOUR:
                for where in (os.path.join(d, "no", "such", "dir", "beats.jsonl"), d):
                    for ok in (True, False):
                        args = ok_args(job, d) if ok else BAD
                        p = run_tool(job, args, where)
                        self.assertEqual(p.returncode == 0, ok, (job, where, args, p.stderr))
                        self.assertNotIn("Traceback", p.stderr, (job, where))
                        lines = [x for x in (p.stdout + p.stderr).splitlines() if x.startswith("NOT CHECKED") and "heartbeat" in x]
                        self.assertEqual(len(lines), 1, (job, where, p.stdout, p.stderr))

    def test_the_result_field_stays_ok_or_fail(self):
        for job in FOUR:
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "beats.jsonl")
                for args in (ok_args(job, d), BAD, ok_args(job, d)):
                    run_tool(job, args, path)
                got = rows(path)
                self.assertEqual(len(got), 3, job)
                for r in got:
                    self.assertEqual(sorted(r), ["job", "result", "ts"], r)
                    self.assertIn(r["result"], ("ok", "fail"), r)

    def test_honesty_check_passes_on_the_branch(self):
        names = sorted(n for n in vars(Beats) if n.startswith("test_"))
        self.assertEqual(names, sorted(METHODS))      # in-process pin of the exact method names
        def ok(ref):
            return subprocess.run(["git", "rev-parse", "--verify", "-q", ref + "^{commit}"], cwd=str(ROOT), capture_output=True).returncode == 0
        base = next((r for r in ("origin/main", "main", "HEAD^") if ok(r)), None)
        if base is None:      # a one-commit checkout: nothing to compare with, so read this file's own text
            with open(__file__) as f:
                self.assertNotRegex(f.read(), r"@unittest\.(skip|expectedFailure)|\.skipTest\(")
            return
        p = subprocess.run([sys.executable, str(HONESTY), "--base", base, "--head", "HEAD", "--repo", str(ROOT)], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
