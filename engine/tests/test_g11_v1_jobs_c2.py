"""Row 1976 (V1 gap P-jobs-c2), part without unknown intervals: drift_hourly is in heartbeat.JOBS, hourly (3600) with a schedule text that says hourly, under the beat name the tool writes.
qa_tick, read_tick and reentry_tick wait for their intervals (Jarvis, tower crontab): their tests are not in this file yet.
Nothing here writes the live KV, the live ledger or GitHub."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "drift_hourly.py"
HONESTY = ROOT / "tools" / "honesty_check.py"
METHODS = {"test_drift_hourly_is_3600", "test_honesty_check_passes_on_the_branch"}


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
        self.assertIsNone(job["at"])
        self.assertEqual(job["tz"], "UTC")
        self.assertIn("hourly", job["schedule"])
        self.assertEqual(set(job), {"interval", "at", "tz", "schedule"})
        self.assertNotIn("drift_hourly", heartbeat.UNSCHEDULED)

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
