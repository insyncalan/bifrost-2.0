"""Plan row 2067 part A (G11): the dry cron line printed by qa_tick, read_tick, reentry_tick, sweep_tick and sweep_events.
Each test runs the real tool with --print-cron in a child process on an empty state folder and checks the dry contract of the line.
The tests pin lines that already print; no product code is changed."""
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

TOOLS = os.path.join(ROOT, "tools")
FORBIDDEN = ("--apply", "--live", "--send", "--send-cmd", "--db")


def interval_of(fields):
    """seconds between two runs, from the 5 time fields; only the shapes the 5 lines use"""
    minute, hour, dom, mon, dow = fields
    if (dom, mon, dow) != ("*", "*", "*"):
        raise AssertionError("day fields are not all *: %r" % (fields,))
    if hour == "*" and re.fullmatch(r"\d+", minute):
        return 3600
    raise AssertionError("schedule shape not known: %r" % (fields,))


class CronA(unittest.TestCase):
    def printed(self, tool, extra, job, minute, lock, log):
        with tempfile.TemporaryDirectory() as state:
            cmd = [sys.executable, "-I", os.path.join(TOOLS, tool), "--print-cron", "--state-dir", state] + extra
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(os.listdir(state), [], "printing wrote a file")
            lines = r.stdout.splitlines()
            self.assertEqual(len(lines), 2, r.stdout)
            self.assertTrue(lines[0].startswith("# "), lines[0])
            line = lines[1]
            self.assertFalse(line.startswith("#"))
            fields = line.split()[:5]
            self.assertEqual(fields[0], str(minute))
            self.assertEqual(interval_of(fields), heartbeat.JOBS[job]["interval"])
            self.assertEqual(line.count("flock -n "), 1)
            toks = shlex.split(line)
            lockfile = toks[toks.index("-n") + 1]
            self.assertEqual(os.path.dirname(lockfile), state)
            self.assertEqual(os.path.basename(lockfile), lock)
            self.assertEqual(line.count(">>"), 1)
            logfile = toks[toks.index(">>") + 1]
            self.assertEqual(os.path.basename(logfile), log)
            self.assertTrue(logfile.endswith(".out"))
            self.assertEqual(toks[-1], "2>&1")
            for flag in FORBIDDEN:
                self.assertNotIn(flag, toks)
            return toks

    def test_qa_tick_line(self):
        self.printed("qa_tick_run.py", ["--job", "qa_tick"], "qa_tick", 31, "qa_tick.cron.lock", "qa_tick.out")

    def test_read_tick_line(self):
        self.printed("qa_tick_run.py", ["--job", "read_tick"], "read_tick", 37, "read_tick.cron.lock", "read_tick.out")

    def test_reentry_tick_line(self):
        self.printed("qa_tick_run.py", ["--job", "reentry_tick"], "reentry_tick", 43, "reentry_tick.cron.lock", "reentry_tick.out")

    def test_sweep_tick_line(self):
        self.printed("sweep_tick.py", [], "sweep_tick", 17, "sweep-tick.cron.lock", "sweep-tick.out")

    def test_sweep_events_line(self):
        toks = self.printed("sweep_events.py", [], "sweep_events", 12, "sweep-events.cron.lock", "sweep-events.out")
        self.assertIn("--write", toks)      # row 2067 AP5: the sweep_events cron line carries --write, as it prints today


if __name__ == "__main__":
    unittest.main()
