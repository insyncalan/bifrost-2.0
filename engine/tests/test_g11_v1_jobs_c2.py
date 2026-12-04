"""Row 1976 (V1 gap P-jobs-c2), part without unknown intervals: drift_hourly is in heartbeat.JOBS, hourly (3600) with a schedule text that says hourly, under the beat name the tool writes.
qa_tick, read_tick and reentry_tick wait for their intervals (Jarvis, tower crontab): their tests are not in this file yet.
Nothing here writes the live KV, the live ledger or GitHub."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "drift_hourly.py"
HONESTY = ROOT / "tools" / "honesty_check.py"
METHODS = {"test_drift_hourly_is_3600", "test_honesty_check_passes_on_the_branch", "test_qa_read_reentry_are_hourly_at_their_minutes", "test_a_silent_job_is_late_after_two_intervals_once", "test_unscheduled_is_empty"}
WANT = {      # Wanda WO-M41811 intervals: every hour, at minutes 31, 37, 43
    "qa_tick": "hourly at minute 31",
    "read_tick": "hourly at minute 37",
    "reentry_tick": "hourly at minute 43",
}


def tool_text():
    with open(TOOL) as f:
        return f.read()


class Jobs(unittest.TestCase):
    def test_drift_hourly_is_3600(self):
        # the tool says it is the hourly check and writes the beat under this name
        text = tool_text()
        self.assertIn("the hourly board=ledger check", text)
        self.assertRegex(text, r'heartbeat\.run\("drift_hourly", ')
        job = heartbeat.JOBS["drift_hourly"]
        self.assertEqual(job["interval"], 3600)
        self.assertEqual(job["at"], "53 *")
        self.assertEqual(job["tz"], "UTC")
        self.assertIn("hourly", job["schedule"])
        self.assertEqual(set(job), {"interval", "at", "tz", "schedule"})
        self.assertNotIn("drift_hourly", heartbeat.UNSCHEDULED)

    def test_qa_read_reentry_are_hourly_at_their_minutes(self):
        for job, schedule in WANT.items():
            self.assertEqual(heartbeat.JOBS[job], dict(interval=3600, at={"qa_tick": "31 *", "read_tick": "37 *", "reentry_tick": "43 *"}[job], tz="UTC", schedule=schedule), job)

    def test_a_silent_job_is_late_after_two_intervals_once(self):
        for job in list(WANT) + ["drift_hourly"]:
            with tempfile.TemporaryDirectory() as d:
                path = Path(d) / "beats.jsonl"
                heartbeat.write(path, job, 1_000_000, "ok")
                sent = []
                late = lambda now: heartbeat.check(path, now, {job: heartbeat.JOBS[job]}, lambda to, text: sent.append(text), record=True)
                self.assertEqual(late(1_000_000 + 2 * 3600), [], job)      # exactly two intervals: not late
                self.assertEqual(late(1_000_000 + 2 * 3600 + 1), [job])
                self.assertEqual(len(sent), 1, job)
                late(1_000_000 + 3 * 3600)      # same stretch: no second escalation
                self.assertEqual(len(sent), 1, job)

    def test_unscheduled_is_empty(self):
        self.assertEqual(tuple(heartbeat.UNSCHEDULED), ())

    def test_honesty_check_passes_on_the_branch(self):
        # the exact test names of this class: none removed, none added without a line here
        names = {n for n in dir(Jobs) if n.startswith("test")}
        self.assertEqual(names, METHODS)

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
