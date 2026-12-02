"""Row 1972 (V1 gap P-intake-cron): docs/feed-install.md holds ONE cron line for `tools/feed_events.py --kv --apply`, every minute (the heartbeat job feed_events has interval 60), with flock and timeout; the doc says the line does nothing live until the tower owner sets BIFROST_FEED_INTAKE_LIVE=1 on purpose.
Nothing here writes the live KV, the live ledger or GitHub: the tool runs only with the switch unset (dry), in a temp folder, and the cron line is read, never installed."""
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "feed-install.md"
TOOL = ROOT / "tools" / "feed_events.py"
HONESTY = ROOT / "tools" / "honesty_check.py"
SWITCH = "BIFROST_FEED_INTAKE_LIVE"
DRY_LINE = "intake: live switch not set, dry"
CRON_RE = re.compile(r"^\s*(\S+ \S+ \S+ \S+ \S+)\s+(.*)$")


def doc_text():
    with open(DOC) as f:
        return f.read()


def intake_lines():
    """The doc's cron lines (five time fields, then a command) that run feed_events with --kv --apply."""
    out = []
    for raw in doc_text().splitlines():
        m = CRON_RE.match(raw)
        if m and "feed_events.py" in m.group(2) and "--kv" in m.group(2) and "--apply" in m.group(2):
            out.append((m.group(1), m.group(2)))
    return out


def clean_env():
    env = dict(os.environ)
    env.pop(SWITCH, None)
    return env


class Doc(unittest.TestCase):
    def test_one_cron_line_every_minute_with_flock(self):
        lines = intake_lines()
        self.assertEqual(len(lines), 1, lines)
        when, cmd = lines[0]
        self.assertEqual(when, "* * * * *")
        self.assertRegex(cmd, r"&& flock -n \S+ timeout -k \d+ \d+ python3 tools/feed_events\.py ")
        self.assertIn(" --kv --apply ", cmd)
        self.assertIn("--state-file ", cmd)
        self.assertIn("--repo insyncalan/clark-plan", cmd)
        self.assertIn("--plan-repo insyncalan/clark-plan", cmd)
        self.assertNotIn("--db", cmd)      # --kv with --db is REFUSED by the tool
        self.assertNotIn(SWITCH, cmd)      # the line never sets the live switch
        # the flock file is not the tool's own lock (STATE.lock): a second lock on it would always find it held
        lock = re.search(r"flock -n (\S+)", cmd).group(1)
        state = re.search(r"--state-file (\S+)", cmd).group(1)
        self.assertNotEqual(lock, state + ".lock")
        # the timeout is under the 60 s interval, so a hung run cannot pile up
        self.assertLess(int(re.search(r"timeout -k \d+ (\d+)", cmd).group(1)), 60)
        # the arguments of the line are the tool's real flags: run them dry (switch unset) in a temp folder
        args = re.search(r"python3 tools/feed_events\.py (.*?) >>", cmd).group(1)
        with tempfile.TemporaryDirectory() as d:
            argv = shlex.split(args.replace("<STATE_DIR>", d))
            p = subprocess.run([sys.executable, str(TOOL)] + argv, cwd=str(ROOT), env=clean_env(), capture_output=True, text=True, timeout=60)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, DRY_LINE), p.stderr)
            self.assertEqual(os.listdir(d), [])

    def test_the_doc_names_the_live_switch_and_who_sets_it(self):
        text = doc_text()
        sentences = [s for s in re.split(r"(?<=[.])\s+|\n\n", text) if SWITCH in s and "cron" in s.lower()]
        self.assertTrue(sentences, "no sentence names the switch next to the cron line")
        s = " ".join(sentences)
        self.assertIn(SWITCH + "=1", s)
        self.assertRegex(s, r"(?i)nothing live|does nothing|dry")
        self.assertRegex(s, r"(?i)tower owner")
        self.assertRegex(s, r"(?i)on purpose")

    def test_cron_interval_matches_the_heartbeat_job(self):
        when, _ = intake_lines()[0]
        minute, rest = when.split(" ", 1)
        self.assertEqual(rest, "* * * *")
        interval = {"*": 60}.get(minute)
        self.assertIsNotNone(interval, "minute field %r is not every minute" % minute)
        job = heartbeat.JOBS["feed_events"]
        self.assertEqual(interval, job["interval"])
        self.assertEqual(job["schedule"], "every minute")


class Tool(unittest.TestCase):
    def test_unset_switch_is_dry(self):
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "intake.json")
            p = subprocess.run([sys.executable, str(TOOL), "--kv", "--apply", "--state-file", state, "--repo", "insyncalan/clark-plan", "--plan-repo", "insyncalan/clark-plan"],
                               cwd=str(ROOT), env=clean_env(), capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(p.stdout.strip().splitlines(), [DRY_LINE])      # 1 dry line
            self.assertEqual(os.listdir(d), [])      # 0 writes: no state file, no lock, no run log

    def test_honesty_check_passes_on_the_branch(self):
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
