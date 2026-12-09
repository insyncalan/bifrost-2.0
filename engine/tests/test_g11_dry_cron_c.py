"""Plan row 2067 part C: the dry cron line each of cut_run, release_tick, release_exec, drift_hourly and heartbeat_tick prints with --print-cron.
Each tool is run for real as a child process with a state folder that must stay empty; nothing is installed and nothing is sent."""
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

FORBIDDEN = ("--apply", "--live", "--send", "--send-cmd", "--db")


def interval_of(fields):
    """seconds between two runs of the five time fields (minute hour dom month dow)"""
    minute, hour = fields[0], fields[1]
    if fields[2:] != ["*", "*", "*"]:
        raise AssertionError(fields)
    if minute.startswith("*/"):
        return int(minute[2:]) * 60
    if hour == "*":
        return 3600
    return 86400 // len(hour.split(","))


class CronC(unittest.TestCase):
    def run_tool(self, tool, make_args):
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as state:
            args = make_args(state)
            r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "tools", tool), "--print-cron"] + args, capture_output=True, text=True,
                               cwd=home, env={"PATH": os.environ.get("PATH", ""), "HOME": home, "BIFROST_HEARTBEATS": os.path.join(tempfile.gettempdir(), "beats-2174.jsonl")}, timeout=60)
            left = sorted(os.listdir(state))
            made = sorted(os.listdir(home))
        self.assertEqual((r.returncode, r.stderr), (0, ""), r)
        self.assertEqual(left, [], "printing wrote a file")
        self.assertEqual(made, [], "printing wrote a file")
        return state, r.stdout.splitlines()

    def check_line(self, line, job, minute_text, log, flock_lock, state):
        f = line.split()
        for tok in FORBIDDEN:
            self.assertNotIn(tok, line.split(), tok)
        self.assertEqual(interval_of(f[:5]), heartbeat.JOBS[job]["interval"], line)
        if minute_text is not None:
            self.assertEqual(f[0], minute_text, line)
        logq = re.escape(shlex.quote(os.path.join(state, "logs", log)) if log != "cut.out" else os.path.join(state, log))
        if job in ("release_tick", "release_exec"):      # row 2181: these two lines REQUIRE the timeout and the NOT CHECKED echo; the others keep the old strict end
            script, name = {"release_tick": ("release_tick_run.py", "release-tick"), "release_exec": ("release_exec.py", "release-exec")}[job]
            q = shlex.quote
            cmd = "python3 %s --state-dir %s --repo-dir %s" % (q(os.path.join(ROOT, "tools", script)), q(state), q(ROOT))
            logp = q(os.path.join(state, "logs", log))
            exact = "%s flock -n %s timeout -k 10 900 %s >> %s 2>&1 || echo \"NOT CHECKED: %s did not run or did not finish (lock held, timeout or error)\" >> %s" % (" ".join(f[:5]), q(os.path.join(state, flock_lock)), cmd, logp, name, logp)
            self.assertEqual(line, exact)      # row 2181: the whole printed line, byte for byte
        else:
            self.assertRegex(line, r" >> %s 2>&1$" % logq)
        self.assertTrue(log.endswith(".out"))
        if flock_lock is None:
            self.assertEqual(line.count("flock"), 0, line)
        else:
            self.assertEqual(line.count("flock -n "), 1, line)
            self.assertIn("flock -n %s " % shlex.quote(os.path.join(state, flock_lock)), line)

    def check_comment_and_line(self, out, state):
        self.assertEqual(len(out), 2, out)
        self.assertEqual(out[0], "# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(os.path.join(state, "logs")))
        return out[1]

    def test_cut_run_line(self):
        state, out = self.run_tool("cut_run.py", lambda s: ["--state", s])
        self.assertEqual(len(out), 1, out)
        line = out[0]
        self.assertTrue(line.startswith("0 8,20 * * * python3 "), line)
        self.assertIn("/tools/cut_run.py --min 1 >> ", line)
        self.check_line(line, "cut_run", "0", "cut.out", None, state)

    def test_release_tick_line(self):
        state, out = self.run_tool("release_tick_run.py", lambda s: ["--state-dir", s])
        line = self.check_comment_and_line(out, state)
        self.assertIn("/tools/release_tick_run.py --state-dir %s " % shlex.quote(state), line)
        self.check_line(line, "release_tick", "20", "release-tick.out", "release-tick-run.cron.lock", state)

    def test_release_exec_line(self):
        state, out = self.run_tool("release_exec.py", lambda s: ["--state-dir", s])
        line = self.check_comment_and_line(out, state)
        self.assertIn("/tools/release_exec.py --state-dir %s " % shlex.quote(state), line)
        self.check_line(line, "release_exec", "25", "release-exec.out", "release-exec.cron.lock", state)

    def test_drift_hourly_line(self):
        state, out = self.run_tool("drift_hourly.py", lambda s: ["--state-dir", s, "--heartbeats", os.path.join(s, "hb.json")])
        line = self.check_comment_and_line(out, state)
        self.assertIn("/tools/drift_hourly.py --kv", line)
        self.check_line(line, "drift_hourly", "25", "drift-hourly.out", "drift-hourly.cron.lock", state)

    def test_heartbeat_tick_line(self):
        state, out = self.run_tool("heartbeat_tick.py", lambda s: ["--file", os.path.join(s, "hb.json"), "--outbox", os.path.join(s, "outbox.db"), "--logs-dir", os.path.join(s, "logs")])
        line = self.check_comment_and_line(out, state)
        self.assertTrue(line.startswith("*/10 * * * * flock -n "), line)
        self.check_line(line, "heartbeat_tick", "*/10", "heartbeat-tick.out", "hb.json.cron.lock", state)


if __name__ == "__main__":
    unittest.main()
