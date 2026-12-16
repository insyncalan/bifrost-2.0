"""P0 (AP5, AP6): the Pipeline page rows: every job with last ran and last result in Dubai time (UTC+4); a UTC tower job also shows its Dubai time.
Reads the heartbeat file only; writes nothing."""
import tempfile
import unittest
from pathlib import Path

from bifrost import db, heartbeat, ledger, panel, red_marker

# 2026-11-30 03:57:00 UTC
T = 1796011020
JOBS = {
    "feed_events": dict(interval=60, at=None, tz="UTC", schedule="every minute"),
    "shadow_daily": dict(interval=86400, at="03:57", tz="UTC", schedule="daily"),
    "never_ran": dict(interval=86400, at=None, tz="UTC", schedule="daily"),
}


class Page(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "hb.jsonl"
        heartbeat.write(self.path, "feed_events", T, "ok")
        heartbeat.write(self.path, "shadow_daily", T, "fail")
        self.rows = {r["job"]: r for r in panel.pipeline_rows(self.path, JOBS)}

    def test_the_page_lists_last_ran_and_last_result_in_dubai_time(self):
        self.assertEqual(list(self.rows), ["feed_events", "shadow_daily", "never_ran"])      # 1 row per job, table order
        self.assertEqual(self.rows["feed_events"]["last_ran"], "2026-11-30 07:57")
        self.assertEqual(self.rows["feed_events"]["last_result"], "ok")
        self.assertEqual(self.rows["shadow_daily"]["last_result"], "fail")
        self.assertEqual(self.rows["never_ran"]["last_ran"], panel.NC)
        self.assertEqual(self.rows["never_ran"]["last_result"], panel.NC)

    def test_a_utc_job_shows_its_dubai_time(self):
        self.assertEqual(self.rows["shadow_daily"]["scheduled_dubai"], "07:57")
        self.assertEqual(self.rows["feed_events"]["scheduled_dubai"], panel.NC)               # no daily time known

    def test_a_job_past_midnight_wraps(self):
        self.assertEqual(panel.dubai_hhmm("22:30"), "02:30")

    def test_the_page_changes_no_file(self):
        before = self.path.read_text()
        panel.pipeline_rows(self.path, JOBS)
        self.assertEqual(self.path.read_text(), before)


if __name__ == "__main__":
    unittest.main()
