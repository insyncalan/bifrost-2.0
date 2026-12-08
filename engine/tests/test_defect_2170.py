"""Row 2170: pickup_tick_run takes an undocumented exit of pickup_path (a traceback, any code but 0, 1, 2) as NOT CHECKED, tick rc 2, with the reason in the log line.
A stub runner is handed in; nothing real is started: no pickup_path, no KV, no Dum-E, no crontab."""
import datetime
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from tests import derived_pins as dp  # noqa: E402

NOW = datetime.datetime(2026, 12, 7, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
TB = "Traceback (most recent call last):\n  File \"x\", line 1, in <module>\nRecursionError: maximum recursion depth exceeded\n"
DOC = json.dumps({"rows": [{"ticket": "1", "action": "pick"}, {"ticket": "2", "action": "pick"}]}, indent=1)


def tick(answer):
    """-> (tick rc, printed lines, log lines) for a stub pickup_path that answers (rc, text) or raises."""
    import pickup_tick_run
    state = tempfile.mkdtemp()
    q = os.path.join(state, "q.json")
    with open(q, "w") as f:
        json.dump(["1", "2"], f)

    def run(argv, timeout, env):
        if isinstance(answer, BaseException):
            raise answer
        return answer
    out = []
    rc = pickup_tick_run.main(["--state-dir", state, "--checkout", "/x/co", "--queue", q], run=run, now=NOW, out=out.append)
    with open(os.path.join(state, "pickup-tick-runs.jsonl")) as f:
        return rc, out, [json.loads(x) for x in f.read().splitlines()]


class Defect2170(unittest.TestCase):
    def test_an_undocumented_exit_is_not_checked_with_the_stderr_line(self):      # AP1
        rc, out, _ = tick((1, TB))
        nc = [x for x in out if x.startswith("NOT CHECKED: pickup_path exited ")]
        self.assertEqual(len(nc), 1, out)
        self.assertEqual(nc[0], "NOT CHECKED: pickup_path exited 1: Traceback (most recent call last):")
        self.assertEqual(rc, 2)
        self.assertRegex(out[-1], r"exit=2$")
        rc, out, _ = tick((1, "boom\nsecond line\n"))      # a crash with a plain message and no json
        self.assertEqual((rc, [x for x in out if x.startswith("NOT CHECKED")]), (2, ["NOT CHECKED: pickup_path exited 1: boom"]))
        rc, out, _ = tick((1, "x" * 500))      # the stderr line is cut
        self.assertEqual(rc, 2)
        self.assertLessEqual(len(out[0]), 300)

    def test_the_runs_log_line_carries_the_reason(self):      # AP2
        rc, _, log = tick((1, TB))
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0]["rc"], log[0]["clean"], log[0]["not_checked"]), (2, False, "pickup_path rc 1"))

    def test_a_documented_refusal_is_not_logged_as_a_crash(self):      # AP3
        for text in ("REFUSED: lead list is empty\n", DOC):      # the REFUSED text on stdout, and a readable result with a failed row
            rc, out, log = tick((1, text))
            self.assertEqual(rc, 1, text)
            self.assertFalse(any("pickup_path exited" in x for x in out), out)
            self.assertNotIn("not_checked", log[0])
            self.assertEqual((log[0]["rc"], log[0]["clean"]), (1, False))
        rc, out, log = tick((1, TB))      # the crash, same rc 1, is told apart
        self.assertEqual((rc, log[0]["rc"]), (2, 2))
        self.assertTrue(any(x.startswith("NOT CHECKED: pickup_path exited 1") for x in out))

    def test_other_undocumented_exit_codes_are_not_checked_and_logged(self):      # C1
        for code in (3, 139, -11):
            rc, out, log = tick((code, "boom\nsecond\n"))
            self.assertEqual((rc, [x for x in out if x.startswith("NOT CHECKED")]), (2, ["NOT CHECKED: pickup_path exited %d: boom" % code]), code)
            self.assertEqual((log[0]["rc"], log[0]["clean"], log[0]["not_checked"]), (2, False, "pickup_path rc %d" % code))
        rc, out, log = tick((139, ""))
        self.assertEqual((rc, out[0], log[0]["not_checked"]), (2, "NOT CHECKED: pickup_path exited 139: (no output)", "pickup_path rc 139"))

    def test_refused_inside_a_traceback_is_still_a_crash(self):      # C2
        tb = TB + "RuntimeError: REFUSED: lead list is empty\n"
        rc, out, log = tick((1, tb))
        self.assertEqual(rc, 2)
        self.assertEqual(out[0], "NOT CHECKED: pickup_path exited 1: Traceback (most recent call last):")
        self.assertEqual(log[0]["not_checked"], "pickup_path rc 1")

    def test_two_files_stay_as_pinned_2170(self):      # AP4. LIMIT: pins two files only (pickup_path.py by its pin, pickup_cron.sh by a sha256 constant); it is NOT a scope test, other files are not checked
        def slurp(rel):
            with open(os.path.join(ROOT, rel), "rb") as f:
                return f.read()
        self.assertEqual(hashlib.sha256(slurp("tools/pickup_path.py")).hexdigest(), dp.frozen_sha("tools/pickup_path.py"))
        self.assertEqual(hashlib.sha256(slurp("tools/pickup_cron.sh")).hexdigest(), "b896d78d079ae61422e97325a9ca3afdc4ba163c55e0f48fdf92be43d8beecc7")

    def test_exit_0_and_2_are_logged_as_today(self):      # AP5
        for code in (0, 2):
            rc, out, log = tick((code, DOC))
            self.assertEqual(rc, code)
            self.assertFalse(any(x.startswith("NOT CHECKED") for x in out), out)
            self.assertEqual(log[0], {"ts": "2026-12-07 12:00", "mode": "dry", "rc": code, "clean": code == 0, "tickets": "2", "picked": "2", "skipped": "0"})
        rc, out, log = tick((2, "NOT CHECKED: the KV is not reachable"))
        self.assertEqual((rc, out[0], "not_checked" in log[0]), (2, "NOT CHECKED: the KV is not reachable", False))


if __name__ == "__main__":
    unittest.main()
