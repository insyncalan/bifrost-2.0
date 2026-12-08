"""Row 1977 (V1 gap P-jobs-c3, part without intervals): sweep_tick, board_tick, ready_fix_tick and auto_stamp_tick write ONE heartbeat per run (result ok or fail only).
The JOBS entries (AP3) carry the intervals ruled by Wanda (WO-M41811): sweep 3600 at minute 17 (Romanoff WO-M42020: the repo cron is 17 * * * *), board 3600 at minute 11, ready_fix 300, auto_stamp 600.
Nothing here writes the live KV, the live ledger or GitHub: the tools run only with --help (ok) or a bad flag (exit 2, fail), in a temp folder."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat
from test_g11_auto_stamp_tick import fact, lint

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HONESTY = TOOLS / "honesty_check.py"
FOUR = ("sweep_tick", "board_tick", "ready_fix_tick", "auto_stamp_tick")
RULED = {
    "sweep_tick": dict(interval=3600, at="17 *", tz="UTC", schedule="hourly at minute 17"),
    "board_tick": dict(interval=3600, at="11 *", tz="UTC", schedule="hourly at minute 11"),
    "ready_fix_tick": dict(interval=300, at="*/5 *", tz="UTC", schedule="every 5 minutes"),
    "auto_stamp_tick": dict(interval=600, at="6-56/10 *", tz="UTC", schedule="every 10 minutes"),
}
METHODS = (
    "test_the_four_are_in_jobs_with_the_ruled_intervals",
    "test_each_tool_writes_one_beat_per_run",
    "test_an_unwritable_beat_file_is_not_checked_not_a_traceback",
    "test_the_result_field_stays_ok_or_fail",
    "test_honesty_check_passes_on_the_branch",
    "test_exit_1_is_an_ok_beat_and_the_process_exits_1",
    "test_exit_2_is_a_fail_beat_and_the_process_exits_2",
    "test_the_helper_maps_codes_and_returns_the_real_code",
    "test_each_tool_main_calls_the_helper",
)


def bad_args(job, d):
    """Arguments of a no-network run that ends with exit 2 (ruling A2: a fail beat)."""
    if job == "sweep_tick":
        return ["--state-dir", d, "--apply"]          # NOT CHECKED: --apply needs --state
    if job == "board_tick":
        return ["--state-dir", d, "--db", "x"]        # refused: no sqlite mode
    if job == "ready_fix_tick":
        return ["--kv", "--db", "x"]                  # refused: --db with --kv
    return ["--no-such-flag-1977"]                    # auto_stamp_tick: a bad flag is exit 2


def one_args(job, d):
    """Arguments of a no-network run that ends with exit 1 (ruling A2: an ok beat), or None when the tool needs the network for it."""
    if job in ("sweep_tick", "board_tick"):
        return ["--state-dir", os.path.join(d, "no-such-folder")]      # REFUSED: not a folder
    if job == "auto_stamp_tick":
        facts = os.path.join(d, "facts1.json")
        with open(facts, "w") as f:
            json.dump([fact(lint=lint(L2=False))], f)                # a failing ticket is a job: exit 1
        return ["--facts", facts]
    return None             # ready_fix_tick exits 1 only after the live KV sweep: driven through the helper below


def ok_args(job, d):
    """Arguments of a run that does no network and no write and ends with exit 0."""
    if job in ("sweep_tick", "board_tick"):
        return ["--state-dir", d, "--print-cron"]
    if job == "auto_stamp_tick":
        facts = os.path.join(d, "facts.json")
        with open(facts, "w") as f:
            f.write("[]")
        return ["--facts", facts]
    return None             # ready_fix_tick has no exit-0 run without the live KV (-h writes no beat, row 2174 AP3)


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
                    args = ok_args(job, d) if ok else bad_args(job, d)
                    if args is None:
                        continue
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
                        args = ok_args(job, d) if ok else bad_args(job, d)
                        if args is None:
                            continue
                        p = run_tool(job, args, where)
                        self.assertEqual(p.returncode == 0, ok, (job, where, args, p.stderr))
                        self.assertNotIn("Traceback", p.stderr, (job, where))
                        lines = [x for x in (p.stdout + p.stderr).splitlines() if x.startswith("NOT CHECKED") and "heartbeat" in x]
                        self.assertEqual(len(lines), 1, (job, where, p.stdout, p.stderr))

    def test_the_result_field_stays_ok_or_fail(self):
        for job in FOUR:
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "beats.jsonl")
                if ok_args(job, d) is None:
                    continue
                for args in (ok_args(job, d), bad_args(job, d), ok_args(job, d)):
                    run_tool(job, args, path)
                got = rows(path)
                self.assertEqual(len(got), 3, job)
                for r in got:
                    self.assertEqual(sorted(r), ["job", "result", "ts"], r)
                    self.assertIn(r["result"], ("ok", "fail"), r)
    def test_exit_1_is_an_ok_beat_and_the_process_exits_1(self):
        for job in FOUR:
            with tempfile.TemporaryDirectory() as d:
                args = one_args(job, d)
                if args is None:
                    continue
                path = os.path.join(d, "beats.jsonl")
                p = run_tool(job, args, path)
                self.assertEqual(p.returncode, 1, (job, args, p.stdout, p.stderr))
                self.assertEqual([(r["job"], r["result"]) for r in rows(path)], [(job, "ok")], job)
        # ready_fix_tick: exit 1 needs the live KV, so its __main__ path (the helper with its job name) runs with a fake fn
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "beats.jsonl")
            self.assertEqual(heartbeat.run_exit1_ok("ready_fix_tick", lambda: 1, path, clock=lambda: 5), 1)
            self.assertEqual(rows(path), [{"job": "ready_fix_tick", "ts": 5, "result": "ok"}])

    def test_exit_2_is_a_fail_beat_and_the_process_exits_2(self):
        for job in FOUR:
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "beats.jsonl")
                p = run_tool(job, bad_args(job, d), path)
                self.assertEqual(p.returncode, 2, (job, p.stdout, p.stderr))
                self.assertEqual([(r["job"], r["result"]) for r in rows(path)], [(job, "fail")], job)

    def test_the_helper_maps_codes_and_returns_the_real_code(self):
        def beat(fn):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "b.jsonl")
                out = None
                try:
                    out = heartbeat.run_exit1_ok("j", fn, path, clock=lambda: 7)
                except BaseException as e:
                    out = ("raised", type(e).__name__, getattr(e, "code", None))
                return out, [r["result"] for r in rows(path)]
        def exits(code):
            def f():
                raise SystemExit(code)
            return f
        def crash():
            raise RuntimeError("x")
        self.assertEqual(beat(lambda: 0), (0, ["ok"]))
        self.assertEqual(beat(lambda: None), (None, ["ok"]))
        self.assertEqual(beat(lambda: 1), (1, ["ok"]))
        self.assertEqual(beat(lambda: 2), (2, ["fail"]))
        self.assertEqual(beat(lambda: 3), (3, ["fail"]))
        self.assertEqual(beat(exits(0)), (("raised", "SystemExit", 0), ["ok"]))
        self.assertEqual(beat(exits(None)), (("raised", "SystemExit", None), ["ok"]))
        self.assertEqual(beat(exits(1)), (("raised", "SystemExit", 1), ["ok"]))
        self.assertEqual(beat(exits(2)), (("raised", "SystemExit", 2), ["fail"]))
        self.assertEqual(beat(exits("boom")), (("raised", "SystemExit", "boom"), ["fail"]))
        self.assertEqual(beat(crash), (("raised", "RuntimeError", None), ["fail"]))
        with tempfile.TemporaryDirectory() as d:      # path None writes nothing and still returns the code; heartbeat.run itself still beats exit 1 as fail
            self.assertEqual(heartbeat.run_exit1_ok("j", lambda: 1, None), 1)
            path = os.path.join(d, "b.jsonl")
            heartbeat.run("j", lambda: 1, path, clock=lambda: 7)
            self.assertEqual([r["result"] for r in rows(path)], ["fail"])

    def test_the_four_are_in_jobs_with_the_ruled_intervals(self):
        for job, want in RULED.items():
            self.assertEqual(heartbeat.JOBS[job], want, job)
            self.assertNotIn(job, heartbeat.UNSCHEDULED, job)

    def test_each_tool_main_calls_the_helper(self):
        for job in FOUR:
            with open(TOOLS / (job + ".py")) as f:
                tail = f.read().split('if __name__ == "__main__":')[-1]
            self.assertIn('heartbeat.run_exit1_ok("%s", main, os.environ.get("BIFROST_HEARTBEATS"))' % job, tail, job)
            self.assertNotIn("heartbeat.run(", tail, job)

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
