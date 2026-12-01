"""G11 heartbeat, piece 1: the JOBS entries of the scheduled ticks, the unscheduled list, the run wrapper in each watched tick tool, and the missed list."""
import re
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat, heartbeat_notify

ROOT = Path(__file__).resolve().parents[2]
SCHEDULED = {"merge_tick_run": 3600, "cut_run": 43200, "rework_tick": 600, "feed_events": 60}
OLD = ("feed_events", "shadow_daily", "drift_daily", "ledger_recompute_daily", "board_apply")
UNSCHEDULED = ("queue_tick", "qa_tick", "read_tick", "release_tick", "merge_failed_tick", "reentry_tick")
T0 = 1_000_000


class Jobs(unittest.TestCase):
    def test_scheduled_ticks_are_in_the_table_unscheduled_are_listed(self):
        for job, iv in SCHEDULED.items():
            self.assertEqual(heartbeat.JOBS[job]["interval"], iv, job)
            self.assertIsNone(heartbeat.JOBS[job]["at"], job)
            self.assertEqual(set(heartbeat.JOBS[job]), {"interval", "at", "tz", "schedule"}, job)
        self.assertEqual(len(heartbeat.JOBS), 8)
        self.assertEqual(tuple(heartbeat.UNSCHEDULED), UNSCHEDULED)
        for job in UNSCHEDULED:
            self.assertNotIn(job, heartbeat.JOBS)
        for job in OLD:
            self.assertEqual(heartbeat.JOBS[job]["interval"], 60 if job == "feed_events" else 86400, job)

    def test_every_watched_tool_is_wrapped_in_heartbeat_run(self):
        names = set(heartbeat.JOBS) - {"shadow_daily", "drift_daily", "ledger_recompute_daily", "board_apply"} | set(heartbeat.UNSCHEDULED)
        self.assertEqual(len(names), 10)
        for name in sorted(names):
            src = (ROOT / "tools" / (name + ".py")).read_text()
            tail = src.split('if __name__ == "__main__":')[-1]
            self.assertIn('sys.exit(heartbeat.run("%s", main, os.environ.get("BIFROST_HEARTBEATS")))' % name, tail, name)
            self.assertNotIn("sys.exit(main())", tail, name)
            self.assertTrue(re.search(r"from bifrost import heartbeat", tail), name)


class Missed(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "beats.jsonl"

    def test_silent_for_two_intervals_is_missed_and_a_fail_beat_is_not(self):
        jobs = {"merge_tick_run": 3600, "rework_tick": 600, "cut_run": 43200}
        heartbeat.write(self.path, "merge_tick_run", T0, "ok")
        heartbeat.write(self.path, "rework_tick", T0, "fail")
        heartbeat.write(self.path, "cut_run", T0, "ok")
        self.assertEqual(heartbeat_notify.missed(self.path, T0 + 1200, jobs), [])          # exactly 2 intervals: not missed
        got = heartbeat_notify.missed(self.path, T0 + 1201, jobs)
        self.assertEqual(got, [{"job": "rework_tick", "last_ts": T0, "age": 1201, "limit": 1200}])   # the fail beat is a beat
        heartbeat.write(self.path, "rework_tick", T0 + 1300, "ok")                          # a newer beat clears it
        self.assertEqual(heartbeat_notify.missed(self.path, T0 + 1301, jobs), [])
        self.assertEqual([m["job"] for m in heartbeat_notify.missed(self.path, T0 + 7201, jobs)], ["merge_tick_run", "rework_tick"])
        self.assertEqual([m["job"] for m in heartbeat_notify.missed(self.path, T0 + 7201, heartbeat.JOBS)], ["merge_tick_run", "rework_tick"])
        self.assertEqual(heartbeat_notify.missed(Path(self.path.parent) / "none", T0 + 10 ** 7, jobs), [])   # no beat file: nothing listed here
        before = self.path.read_text()
        heartbeat_notify.missed(self.path, T0 + 10 ** 7, jobs)
        self.assertEqual(self.path.read_text(), before)


if __name__ == "__main__":
    unittest.main()
