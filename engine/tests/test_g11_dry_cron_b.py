"""Plan row 2067 part B (G11): the dry cron line printed by build_results, board_read, pickup_queue_run and rework_tick_run.
Each test runs the real tool with --print-cron against a state folder that does not exist yet, then checks the dry contract of the printed line."""
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import heartbeat  # noqa: E402

FORBIDDEN = ("--apply", "--live", "--send", "--send-cmd", "--db", "--write")


class CronB(unittest.TestCase):
    def printed(self, tool):
        base = tempfile.mkdtemp()
        state = os.path.join(base, "state")
        cmd = [sys.executable, "-I", os.path.join(ROOT, "tools", tool + ".py"), "--print-cron", "--state-dir", state]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=base, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(state), "printing created the state folder")
        self.assertEqual(os.listdir(base), [], "printing wrote a file")
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 2, r.stdout)
        self.assertTrue(lines[0].startswith("#"))
        self.assertFalse(lines[1].startswith("#"))
        return lines[1], state

    def check(self, tool, job, minute, log, lock):
        line, state = self.printed(tool)
        fields = line.split(None, 5)
        self.assertEqual(len(fields), 6)
        self.assertEqual(fields[0], minute)
        self.assertEqual(fields[1:5], ["*", "*", "*", "*"])
        step = int(minute.split("/")[1])
        self.assertEqual(step * 60, heartbeat.JOBS[job]["interval"])
        toks = shlex.split(fields[5])
        self.assertEqual(toks[0], "flock")
        self.assertEqual(toks[1], "-n")
        self.assertEqual(toks.count("flock"), 1)
        self.assertEqual(os.path.dirname(toks[2]), state)
        self.assertEqual(os.path.basename(toks[2]), lock)
        self.assertEqual(toks[-3], ">>")
        self.assertEqual(toks[-2], os.path.join(state, "logs", log))
        self.assertTrue(toks[-2].endswith(".out"))
        self.assertEqual(toks[-1], "2>&1")
        for flag in FORBIDDEN:
            self.assertNotIn(flag, toks)
        self.assertIsNone(re.search(r"--(apply|live|send|db)\b", line))

    def test_build_results_line(self):
        self.check("build_results", "build_results", "2-57/5", "build-results.out", "build-results.cron.lock")

    def test_board_read_line(self):
        self.check("board_read", "board_read", "2-57/5", "board-read.out", "board-read.cron.lock")

    def test_pickup_queue_run_line(self):
        self.check("pickup_queue_run", "pickup_queue_run", "1-56/5", "pickup-queue.out", "pickup-queue.cron.lock")

    def test_rework_tick_run_line(self):
        self.check("rework_tick_run", "rework_tick_run", "*/5", "rework-tick.out", "rework-tick.cron.lock")


if __name__ == "__main__":
    unittest.main()
