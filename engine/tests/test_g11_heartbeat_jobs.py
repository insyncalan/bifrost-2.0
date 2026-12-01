"""G11 heartbeat, piece 1: the JOBS entries of the scheduled ticks, the unscheduled list, the run wrapper in each watched tick tool, and the missed list."""
import os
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


    def test_an_unreadable_beat_file_is_not_checked_not_nothing_missed(self):
        jobs = {"rework_tick": 600}
        self.assertEqual(heartbeat_notify.missed(self.path, T0, jobs), [])                  # a file that does not exist: no beats
        with self.assertRaises(heartbeat_notify.BeatsUnreadable):
            heartbeat_notify.missed(self.path.parent, T0, jobs)                             # a directory
        self.path.write_text("")
        os.chmod(self.path, 0)
        try:
            if os.access(self.path, os.R_OK):
                return                                                                      # a user that ignores modes: the directory case above is the proof
            with self.assertRaises(heartbeat_notify.BeatsUnreadable):
                heartbeat_notify.missed(self.path, T0, jobs)
        finally:
            os.chmod(self.path, 0o600)


def _outcome(fn):
    try:
        return ("return", fn())
    except SystemExit as e:
        return ("exit", e.code)
    except BaseException as e:
        return ("raise", type(e).__name__)


class RunWrapper(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def bad_paths(self):
        ro = self.dir / "ro.jsonl"
        if not ro.exists():
            ro.write_text("")
            os.chmod(ro, 0o400)
        return [str(self.dir / "no" / "such" / "beats.jsonl"), str(self.dir), str(ro), "/dev/full"]

    def test_a_failed_beat_write_never_changes_the_ticks_outcome(self):
        def sysexit3():
            raise SystemExit(3)

        def valerr():
            raise ValueError("x")

        def kbd():
            raise KeyboardInterrupt()
        for main in (lambda: 0, lambda: 2, lambda: None, valerr, sysexit3, kbd):
            alone = _outcome(main)
            for path in self.bad_paths():
                self.assertEqual(_outcome(lambda: heartbeat.run("rework_tick", main, path)), alone, path)

    def test_system_exit_zero_or_none_is_ok_other_codes_fail(self):
        for code, result in ((0, "ok"), (None, "ok"), (3, "fail"), ("boom", "fail")):
            path = self.dir / ("b%s.jsonl" % repr(code))

            def main(code=code):
                raise SystemExit(code)
            with self.assertRaises(SystemExit) as cm:
                heartbeat.run("rework_tick", main, path, clock=lambda: T0)
            self.assertEqual(cm.exception.code, code)
            self.assertEqual(heartbeat.read(path), [{"job": "rework_tick", "ts": T0, "result": result}])


if __name__ == "__main__":
    unittest.main()
