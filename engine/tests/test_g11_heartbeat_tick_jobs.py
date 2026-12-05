"""Row 1961 (G11): the pickup and exit tick wrappers report to the heartbeat: their JOBS entries, the run wrapper in each __main__, and the late list."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat

ROOT = Path(__file__).resolve().parents[2]
T0 = 1_000_000
WANT = {
    "pickup_tick_run": dict(interval=300, at="3-58/5 *", tz="UTC", schedule="every 5 minutes"),
    "exit_tick_run": dict(interval=3600, at="14 *", tz="UTC", schedule="hourly at minute 14"),
}


class Beats(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "beats.jsonl"

    def test_jobs_lists_pickup_and_exit_hourly(self):
        for job, cfg in WANT.items():
            self.assertEqual(heartbeat.JOBS.get(job), cfg, job)
        self.assertEqual(heartbeat.JOBS["merge_tick_run"]["interval"], 3600)

    def test_each_wrapper_main_is_wrapped_in_heartbeat_run(self):
        for name in WANT:
            self.assertIn(name, heartbeat.JOBS, name)
            src = (ROOT / "tools" / (name + ".py")).read_text()
            tail = src.split('if __name__ == "__main__":')[-1]
            self.assertIn('sys.exit(heartbeat.run("%s", main, os.environ.get("BIFROST_HEARTBEATS")))' % name, tail, name)
            self.assertNotIn("sys.exit(main())", tail, name)
            self.assertIn("from bifrost import heartbeat", tail, name)
        # the run wrapper keeps the wrapper's exit code and prints nothing of its own
        for code in (0, 2, 75):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                got = heartbeat.run("pickup_tick_run", lambda code=code: code, str(self.path), clock=lambda: T0)
            self.assertEqual(got, code)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_a_silent_pickup_and_exit_are_both_late(self):
        for name in WANT:
            heartbeat.run(name, lambda: 0, str(self.path), clock=lambda: T0)
        rows = heartbeat.read(self.path)
        self.assertEqual(sorted(r["job"] for r in rows), sorted(WANT))       # 1 beat line per run
        sent = []
        late = lambda now: heartbeat.check(self.path, now, heartbeat.JOBS, lambda to, text: sent.append(text), record=False)
        self.assertEqual(late(T0 + 2 * 300), [])                             # exactly 2 intervals of the shortest job: not late
        self.assertEqual(late(T0 + 2 * 300 + 1), ["pickup_tick_run"])        # pickup (300 s) late, exit (3600 s) not
        self.assertEqual(sorted(late(T0 + 2 * 3600 + 1)), sorted(WANT))      # 2 jobs late
        self.assertEqual(len(late(T0 + 2 * 3600 + 1)), 2)


if __name__ == "__main__":
    unittest.main()
