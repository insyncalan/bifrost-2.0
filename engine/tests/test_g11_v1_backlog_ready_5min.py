"""Row 2317 (V1 recount FAIL 2): Backlog to Ready in 5 minutes by ONE chained tick, tools/backlog_ready_tick.py (feed_events, board_read, ready_fix_tick), one cron line every minute, dry by default.
AP1 is computed from the real heartbeat.JOBS and the real hop order of the tool. The run time of a hop on the tower is NOT measured here: it is the declared constant below. No test is skipped."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import heartbeat  # noqa: E402
import backlog_ready_tick as chain  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "backlog_ready_tick.py")
# NOT CHECKED: run time on the tower, Jarvis reads it (open question 1 of row 2317). 60 s per hop is a DECLARED figure, not a measure: the PM stop line is 4 minutes for the three together (80 s each); 60 s keeps 60 s of room.
HOP_RUN_SECONDS = 60
OLD_CHAIN = ("feed_events", "board_read", "ready_fix_tick")


def hop_names():
    return tuple(h[0] for h in chain.HOPS)


def minutes(at):
    from test_g11_heartbeat_schedules import minutes_hours
    return minutes_hours(at)[0]



class Chain(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.state = d.name
        b = tempfile.TemporaryDirectory()
        self.addCleanup(b.cleanup)
        self.beats = b.name      # the beat of the wrapper goes to its own folder, outside the state folder

    def go(self, extra=(), codes=None, seen=None):
        calls = [] if seen is None else seen
        out = []

        def run(argv, timeout):
            calls.append(os.path.basename(argv[1]))
            code = (codes or {}).get(os.path.basename(argv[1]), 0)
            if isinstance(code, BaseException):
                raise code
            return code, "ran %s" % os.path.basename(argv[1])
        rc = chain.main(["--state-dir", self.state] + list(extra), run=run, out=out.append)
        return rc, calls, out

    def env(self):
        return {"PATH": os.environ.get("PATH", ""), "HOME": self.state, "BIFROST_HEARTBEATS": os.path.join(self.beats, "hb.jsonl")}

    LIVE = ("--write", "--requester", "r", "--feed-state", "F", "--fix-state", "X")

    def test_backlog_to_ready_worst_case_is_at_most_300_seconds_from_jobs(self):
        """AP1: worst case = the run interval of the chain job (JOBS) + the run times of its three hops, in the tool's hop order."""
        self.assertEqual(hop_names(), OLD_CHAIN)
        job = heartbeat.JOBS["backlog_ready_tick"]
        self.assertEqual(minutes(job["at"]), set(range(60)), "the chain job must run every minute")
        self.assertEqual(job["interval"], 60)
        for h in hop_names():
            self.assertIn(h, heartbeat.JOBS, h)
        worst = job["interval"] + len(hop_names()) * HOP_RUN_SECONDS
        self.assertEqual(worst, 240)
        self.assertLessEqual(worst, 300)
        # not vacuous: the three old jobs on their own lines (interval of the slowest wait of each hop plus run times) are over 300
        old = sum(heartbeat.JOBS[h]["interval"] for h in OLD_CHAIN) + len(OLD_CHAIN) * HOP_RUN_SECONDS
        self.assertGreater(old, 300)
        # the run time at which the target breaks is named: 80 s each
        self.assertGreater(job["interval"] + 3 * 81, 300)
        self.assertLessEqual(job["interval"] + 3 * 80, 300)

    def test_the_chain_runs_the_hops_in_order_and_stops_on_error(self):
        rc, calls, out = self.go(self.LIVE)
        self.assertEqual((rc, calls), (0, ["feed_events.py", "board_read.py", "ready_fix_tick.py"]))
        rc, calls, out = self.go(self.LIVE, codes={"feed_events.py": 2})
        self.assertEqual((rc, calls), (2, ["feed_events.py"]))
        self.assertTrue(any("hop feed_events failed (exit 2)" in x for x in out), out)
        self.assertEqual(os.listdir(self.state), [], "the tool wrote a file of its own")
        rc, calls, _ = self.go(self.LIVE, codes={"board_read.py": 2})
        self.assertEqual((rc, calls), (2, ["feed_events.py", "board_read.py"]))
        rc, calls, _ = self.go(self.LIVE, codes={"ready_fix_tick.py": 1})      # ready_fix_tick exit 1 = ran and reported a finding (its own heartbeat wrapper reads it ok)
        self.assertEqual((rc, len(calls)), (0, 3))
        rc, calls, out = self.go(self.LIVE, codes={"board_read.py": subprocess.TimeoutExpired("x", 1)})
        self.assertEqual((rc, calls), (2, ["feed_events.py", "board_read.py"]))
        rc, calls, out = self.go(self.LIVE, codes={"feed_events.py": FileNotFoundError("x")})
        self.assertEqual((rc, calls), (2, ["feed_events.py"]))

    def test_the_chain_is_dry_without_the_write_flag(self):
        before = sorted(os.listdir(self.state))
        rc, calls, out = self.go()
        self.assertEqual((rc, calls), (0, []), "a dry run runs no hop")
        self.assertEqual(sum(1 for x in out if x.startswith("dry: would run hop")), 3)
        for want, line in zip(OLD_CHAIN, out):
            self.assertIn("%s.py" % want, line)
        for line in out:
            for flag in ("--apply", "--write"):
                self.assertNotIn(flag, line.replace("backlog_ready_tick hops=3 mode=dry", ""), line)
        self.assertEqual(sorted(os.listdir(self.state)), before, "a dry run wrote a file")
        rc, calls, out = self.go(["--write"])
        self.assertEqual((rc, calls), (2, []), "--write without its arguments is refused, nothing run")
        self.assertEqual(sorted(os.listdir(self.state)), before)

    def test_the_tool_prints_the_cron_of_its_jobs_entry(self):
        r = subprocess.run([sys.executable, TOOL, "--print-cron"], capture_output=True, text=True, cwd=self.state,
                           env=self.env(), timeout=60)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 1, lines)
        f = lines[0].split()
        self.assertEqual(" ".join(f[:2]), heartbeat.JOBS["backlog_ready_tick"]["at"])
        self.assertEqual(f[2:5], ["*", "*", "*"])
        self.assertTrue(any(x.endswith("/tools/backlog_ready_tick.py") for x in f), lines[0])
        for tok in ("--write", "--apply"):
            self.assertNotIn(tok, f)
        self.assertEqual(os.listdir(self.state), [], "printing wrote a file")
        self.assertEqual(lines[0], chain.cron_text(heartbeat.cron_line("backlog_ready_tick", ROOT, "python3")))

    def test_a_second_run_while_one_is_running_is_skipped(self):
        """AP5: the printed cron line carries flock -n; with a real lock file held by one run, the same line started again does not run the tool."""
        r = subprocess.run([sys.executable, TOOL, "--print-cron"], capture_output=True, text=True, timeout=60, cwd=self.state,
                           env=self.env())
        line = r.stdout.strip()
        self.assertIn(" flock -n STATE/backlog-ready.cron.lock ", line)
        os.mkdir(os.path.join(self.state, "logs"))
        cmd = line.split(" ", 5)[5].replace("STATE", self.state).replace("LOGS", os.path.join(self.state, "logs"))
        lock = os.path.join(self.state, "backlog-ready.cron.lock")
        env = {"PATH": os.environ.get("PATH", ""), "HOME": self.state}
        first = subprocess.Popen(["flock", "-n", lock, "sleep", "3"])      # run 1: holds the lock
        try:
            deadline = time.time() + 5
            while time.time() < deadline and not os.path.exists(lock):
                time.sleep(0.05)
            time.sleep(0.3)
            late = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(late.returncode, 1, late)      # flock -n: lock busy, nothing run
            self.assertEqual(os.path.getsize(os.path.join(self.state, "logs", "backlog-ready.out")) if os.path.exists(os.path.join(self.state, "logs", "backlog-ready.out")) else 0, 0, "the skipped run ran the tool")
        finally:
            first.wait(timeout=10)
        free = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, env=env, timeout=30)      # control: lock free, the run happens (dry: 3 hop lines)
        self.assertEqual(free.returncode, 0, free)
        with open(os.path.join(self.state, "logs", "backlog-ready.out")) as f:
            self.assertEqual(f.read().count("dry: would run hop"), 3)


if __name__ == "__main__":
    unittest.main()
