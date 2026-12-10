"""Row 1942: the heartbeat_tick tick has its own JOBS entry, so the panel shows its beat and a tick that stops beating is visible."""
import io
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat, heartbeat_notify, panel

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import heartbeat_tick  # noqa: E402
from tests import derived_pins as dp  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
T0 = 1_700_000_000
OLD8 = {
    "feed_events": dict(interval=60, at="* *", tz="UTC", schedule="every minute"),
    "shadow_daily": dict(interval=86400, at="59 23", tz="UTC", schedule="daily"),
    "drift_daily": dict(interval=86400, at="58 23", tz="UTC", schedule="daily"),
    "ledger_recompute_daily": dict(interval=86400, at="57 23", tz="UTC", schedule="daily"),
    "board_apply": dict(interval=86400, at="15 0", tz="UTC", schedule="daily"),
    "merge_tick_run": dict(interval=300, at="2-57/5 *", tz="UTC", schedule="every 5 minutes"),
    "cut_run": dict(interval=43200, at="0 8,20", tz="UTC", schedule="08:00 and 20:00 UTC"),
    "rework_tick": dict(interval=600, at="1-51/10 *", tz="UTC", schedule="every 10 minutes"),
}


class JobsEntry(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "beats.jsonl"

    def fresh_others(self, at=T0):
        for j in list(OLD8) + ["pickup_tick_run", "exit_tick_run", "queue_tick", "release_tick", "merge_failed_tick", "merge_failed_run", "drift_hourly", "qa_tick", "read_tick", "reentry_tick", "sweep_tick", "board_tick", "ready_fix_tick", "auto_stamp_tick", "pickup_queue_run", "release_exec", "rework_tick_run", "event_writers_tick", "board_read", "sweep_events", "build_results", "build_progress_tick", "rework_notify_run", "byeye_tick", "exit_facts_run", "sweep_comments", "backlog_ready_tick"]:
            heartbeat.write(self.path, j, at, "ok")

    def run_tool(self, now):
        out = []
        rc = heartbeat_tick.main(["--file", str(self.path)], now=now, out=out.append, jobs=heartbeat.JOBS, unscheduled=())
        return rc, out

    def test_heartbeat_tick_entry_is_600_s_every_10_minutes_and_the_table_has_nine(self):
        self.assertEqual(heartbeat.JOBS["heartbeat_tick"], dict(interval=600, at="2-52/10 *", tz="UTC", schedule="every 10 minutes"))
        self.assertEqual(len(heartbeat.JOBS), dp.jobs_count())
        for j, cfg in OLD8.items():
            self.assertEqual(heartbeat.JOBS[j], cfg, j)
        self.assertEqual(set(heartbeat.JOBS), set(OLD8) | {"heartbeat_tick", "pickup_tick_run", "exit_tick_run", "queue_tick", "release_tick", "merge_failed_tick", "merge_failed_run", "drift_hourly", "qa_tick", "read_tick", "reentry_tick", "sweep_tick", "board_tick", "ready_fix_tick", "auto_stamp_tick", "pickup_queue_run", "release_exec", "rework_tick_run", "event_writers_tick", "board_read", "sweep_events", "build_results", "build_progress_tick", "rework_notify_run", "byeye_tick", "exit_facts_run", "sweep_comments", "backlog_ready_tick"})

    def test_heartbeat_tick_is_missed_after_1200_s_not_at_1200_s(self):
        heartbeat.write(self.path, "heartbeat_tick", T0, "ok")
        self.assertEqual([m for m in heartbeat_notify.missed(self.path, T0 + 1200) if m["job"] == "heartbeat_tick"], [])
        got = [m for m in heartbeat_notify.missed(self.path, T0 + 1201) if m["job"] == "heartbeat_tick"]
        self.assertEqual(got, [{"job": "heartbeat_tick", "last_ts": T0, "age": 1201, "limit": 1200}])

    def test_panel_row_shows_the_tick_beat_or_not_checked(self):
        rows = {r["job"]: r for r in panel.pipeline_rows(self.path)}
        self.assertEqual(rows["heartbeat_tick"]["last_ran"], panel.NC)
        self.assertEqual(rows["heartbeat_tick"]["last_result"], panel.NC)
        heartbeat.write(self.path, "heartbeat_tick", T0, "fail")
        rows = {r["job"]: r for r in panel.pipeline_rows(self.path)}
        self.assertEqual(rows["heartbeat_tick"]["last_ran"], "2023-11-15 02:13")      # T0 = 22:13 UTC = 02:13 Dubai next day
        self.assertEqual(rows["heartbeat_tick"]["last_result"], "fail")
        self.assertEqual(len(rows), dp.jobs_count())

    def test_tool_reports_its_own_old_beat_as_missed(self):
        self.fresh_others(T0 + 1300)
        heartbeat.write(self.path, "heartbeat_tick", T0, "ok")
        rc, out = self.run_tool(T0 + 1300)
        mine = [ln for ln in out if ln.startswith("missed: heartbeat_tick")]
        self.assertEqual(mine, ["missed: heartbeat_tick last ts %d age 1300 s limit 1200 s" % T0])
        self.assertEqual(len([ln for ln in out if ln.startswith("missed:")]), 1)
        self.assertEqual([ln for ln in out if ln.startswith("NOT CHECKED")], [])
        self.assertEqual(rc, 1)

    def test_first_run_without_a_beat_is_not_checked_never_missed(self):
        self.fresh_others()
        line = "NOT CHECKED: heartbeat_tick: no beat ever"
        rc, out = self.run_tool(T0 + 5)
        self.assertEqual(out.count(line), 1)
        self.assertEqual([ln for ln in out if ln.startswith("missed:")], [])
        self.assertEqual(rc, 2)
        heartbeat.run("heartbeat_tick", lambda: 0, self.path, clock=lambda: T0 + 5)
        rc, out = self.run_tool(T0 + 10)
        self.assertEqual([ln for ln in out if "heartbeat_tick" in ln and ln.startswith(("NOT CHECKED", "missed"))], [])

    def test_tool_tail_has_the_wrapper_import_like_the_other_tools(self):
        tail = (ROOT / "tools" / "heartbeat_tick.py").read_text().split('if __name__ == "__main__":')[-1]
        self.assertIn("from bifrost import heartbeat", tail)

    def test_old_jobs_output_is_the_same_with_and_without_the_new_entry(self):
        rnd = random.Random(1942)
        names = list(OLD8)
        for n in range(100):
            p = Path(self.path.parent) / ("f%d.jsonl" % n)
            now = T0 + rnd.randint(0, 200000)
            for _ in range(rnd.randint(0, 20)):
                heartbeat.write(p, rnd.choice(names + ["heartbeat_tick"]), now - rnd.randint(0, 300000), rnd.choice(["ok", "fail"]))
            old = lambda xs: [x for x in xs if (x["job"] if isinstance(x, dict) else x) in OLD8 or (isinstance(x, str) and not any(j in x for j in ("heartbeat_tick", "pickup_tick_run", "exit_tick_run", "queue_tick", "release_tick", "merge_failed_tick", "merge_failed_run", "drift_hourly", "qa_tick", "read_tick", "reentry_tick", "sweep_tick", "board_tick", "ready_fix_tick", "auto_stamp_tick", "pickup_queue_run", "release_exec", "rework_tick_run", "event_writers_tick", "board_read", "sweep_events", "build_results", "build_progress_tick", "rework_notify_run", "byeye_tick", "exit_facts_run", "sweep_comments", "backlog_ready_tick")))]
            self.assertEqual(old(heartbeat_notify.missed(p, now, OLD8)), old(heartbeat_notify.missed(p, now, heartbeat.JOBS)), n)
            self.assertEqual(old(heartbeat_notify.not_checked(p, OLD8, now)),
                             old(heartbeat_notify.not_checked(p, heartbeat.JOBS, now)), n)
            self.assertEqual(panel.pipeline_rows(p, OLD8), [r for r in panel.pipeline_rows(p) if r["job"] in OLD8], n)


if __name__ == "__main__":
    unittest.main()
