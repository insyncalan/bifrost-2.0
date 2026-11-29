"""P0 (AP1-AP4): every engine job writes one heartbeat per run (name, time, result); two missed intervals raise ONE escalation to Jarvis and Wanda.
No real send: the notifier is a fake list. NOT CHECKED: the job schedules (JOBS) against the tower crontab."""
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

T0 = 1_000_000
JOBS = {"feed_events": 60, "shadow_daily": 86400}


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "heartbeats.jsonl"
        self.sent = []

    def notify(self, to, text):
        self.sent.append((tuple(to), text))


class Write(Base):
    def test_a_run_writes_one_heartbeat(self):
        heartbeat.run("feed_events", lambda: 0, self.path, clock=lambda: T0)
        beats = heartbeat.read(self.path)
        self.assertEqual(beats, [{"job": "feed_events", "ts": T0, "result": "ok"}])

    def test_a_failed_run_is_a_heartbeat_with_result_fail(self):
        code = heartbeat.run("feed_events", lambda: 2, self.path, clock=lambda: T0)
        self.assertEqual(code, 2)
        self.assertEqual(heartbeat.read(self.path), [{"job": "feed_events", "ts": T0, "result": "fail"}])
        self.assertEqual(heartbeat.check(self.path, T0 + 60, JOBS, self.notify), [])       # a fail is on time, not missing
        self.assertEqual(self.sent, [])

    def test_a_raising_run_writes_fail_and_still_raises(self):
        def boom():
            raise RuntimeError("x")
        with self.assertRaises(RuntimeError):
            heartbeat.run("feed_events", boom, self.path, clock=lambda: T0)
        self.assertEqual(heartbeat.read(self.path)[0]["result"], "fail")

    def test_no_path_writes_nothing_and_still_runs(self):
        self.assertEqual(heartbeat.run("feed_events", lambda: 0, None, clock=lambda: T0), 0)


class Missing(Base):
    def beat(self, job, ts, result="ok"):
        heartbeat.write(self.path, job, ts, result)

    def test_two_missed_intervals_raise_one_escalation(self):
        self.beat("feed_events", T0)
        self.beat("shadow_daily", T0)
        missing = heartbeat.check(self.path, T0 + 121, JOBS, self.notify)
        self.assertEqual(missing, ["feed_events"])
        self.assertEqual(len(self.sent), 1)
        to, text = self.sent[0]
        self.assertEqual(to, ("Jarvis", "Wanda"))
        self.assertIn("feed_events", text)
        heartbeat.check(self.path, T0 + 500, JOBS, self.notify)                           # still missing: no second escalation
        self.assertEqual(len(self.sent), 1)

    def test_a_new_heartbeat_rearms_the_escalation(self):
        self.beat("feed_events", T0)
        heartbeat.check(self.path, T0 + 121, JOBS, self.notify)
        self.beat("feed_events", T0 + 130)
        heartbeat.check(self.path, T0 + 140, JOBS, self.notify)
        heartbeat.check(self.path, T0 + 130 + 121, JOBS, self.notify)
        self.assertEqual(len(self.sent), 2)

    def test_an_on_time_job_raises_nothing(self):
        self.beat("feed_events", T0)
        self.beat("shadow_daily", T0 - 86400)
        self.assertEqual(heartbeat.check(self.path, T0 + 120, JOBS, self.notify), [])      # exactly 2 intervals is not yet late
        self.assertEqual(self.sent, [])

    def test_a_daily_job_is_late_after_two_days(self):
        self.beat("shadow_daily", T0)
        self.beat("feed_events", T0 + 2 * 86400)
        self.assertEqual(heartbeat.check(self.path, T0 + 2 * 86400, JOBS, self.notify), [])
        self.assertEqual(heartbeat.check(self.path, T0 + 2 * 86400 + 1, JOBS, self.notify), ["shadow_daily"])

    def test_a_job_never_seen_is_not_checked_not_missing(self):
        out = heartbeat.check(self.path, T0, JOBS, self.notify)
        self.assertEqual(out, [])
        self.assertEqual(self.sent, [])
        self.assertEqual(heartbeat.never_seen(self.path, JOBS), ["feed_events", "shadow_daily"])

    def test_the_real_table_names_the_tools_jobs(self):
        self.assertIn("feed_events", heartbeat.JOBS)
        self.assertEqual(heartbeat.JOBS["feed_events"]["interval"], 60)


class Cli(Base):
    def test_the_dry_check_prints_and_does_not_record(self):
        import contextlib
        import io
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
        import heartbeat_check
        heartbeat.write(self.path, "feed_events", T0, "ok")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = heartbeat_check.main(["--file", str(self.path)], now=T0 + 500)
        self.assertEqual(code, 1)
        self.assertIn("would escalate to Jarvis+Wanda", out.getvalue())
        self.assertEqual([r for r in heartbeat._lines(self.path) if r.get("kind") == "escalation"], [])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(heartbeat_check.main(["--file", str(self.path), "--live"], now=T0 + 500), 2)
            self.assertEqual(heartbeat_check.main([], now=T0), 2)


if __name__ == "__main__":
    unittest.main()
