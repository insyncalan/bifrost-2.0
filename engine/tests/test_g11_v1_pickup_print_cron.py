"""Row 1981 (V1 gap pickup-print-cron): `tools/pickup_tick_run.py --print-cron` prints the every-5-minutes line (`*/5 * * * *`) with flock and timeout,
the same cadence as the install doc and the heartbeat JOBS interval (300 s). Nothing real is started: the subprocess call and the clock are handed in."""
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
DOC = ROOT / "docs" / "pickup-tick-install.md"
HONESTY = ROOT / "tools" / "honesty_check.py"
PIN_TEST = ROOT / "engine" / "tests" / "test_pickup_tick_run.py"
NOW = datetime.datetime(2026, 12, 2, 16, 40, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
CRON_RE = re.compile(r"^\s*(\S+ \S+ \S+ \S+ \S+)\s+(flock -n .*)$")


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout, env):
        self.calls.append((list(argv), timeout))
        return 0, "{}"


def seconds(when):
    """The cadence of a five-field cron time in seconds: `*/N * * * *` is N minutes, `M * * * *` is hourly; anything else is None."""
    minute, rest = when.split(" ", 1)
    if rest != "* * * *":
        return None
    m = re.fullmatch(r"\*/(\d+)", minute)
    if m:
        return int(m.group(1)) * 60
    if re.fullmatch(r"\d+", minute):
        return 3600
    return None


class Cron(unittest.TestCase):
    def printed(self):
        import pickup_tick_run
        lines = []
        with tempfile.TemporaryDirectory() as d:
            state = os.path.join(d, "state")
            os.makedirs(state)
            queue = os.path.join(d, "queue.json")
            with open(queue, "w") as f:
                json.dump(["1"], f)
            fake = Fake()
            rc = pickup_tick_run.main(["--print-cron", "--state-dir", state, "--checkout", "/x/co", "--python", "/x/py", "--queue", queue,
                                       "--quote", "pickup 1, as relayed", "--apply"], run=fake, now=NOW, out=lines.append)
        self.assertEqual((rc, fake.calls), (0, []))
        return [x for x in lines if not x.startswith("#")]

    def test_print_cron_is_every_5_minutes_with_flock_and_timeout(self):
        cron = self.printed()
        self.assertEqual(len(cron), 1, cron)
        self.assertTrue(cron[0].startswith("*/5 * * * * flock -n "), cron[0])
        self.assertIn("timeout -k 10 600", cron[0])
        self.assertNotIn("--apply", cron[0])

    def test_printed_line_doc_and_jobs_agree(self):
        printed = " ".join(self.printed()[0].split()[:5])
        with open(DOC) as f:
            doc = [m.group(1) for m in map(CRON_RE.match, f.read().splitlines()) if m and "pickup_tick_run.py" in m.group(2)]
        self.assertEqual(len(doc), 1, doc)
        job = heartbeat.JOBS["pickup_tick_run"]["interval"]
        self.assertEqual((seconds(printed), seconds(doc[0]), job), (300, 300, 300), (printed, doc, job))

    def test_no_hourly_minute_is_printed(self):
        import pickup_tick_run
        self.assertFalse(hasattr(pickup_tick_run, "CRON_MINUTE"))
        minute = self.printed()[0].split()[0]
        self.assertNotRegex(minute, r"^\d+$")

    def test_the_pinned_cron_test_is_converted_not_deleted(self):
        with open(PIN_TEST) as f:
            text = f.read()
        m = re.search(r"^class Cron\(.*?(?=^class )", text, re.S | re.M)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("def test_the_printed_line_is_never_live(self):", body)
        self.assertIn(r'assertRegex(self.lines[1], r"^\*/5 \* \* \* \* flock -n ")', body)
        self.assertNotIn(r"\d+ \* \* \* \*", body)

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
