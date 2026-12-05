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


class RedChipOnThePage(unittest.TestCase):
    """R8: a ticket sent back at hour 5 shows a red chip on the Pipeline page itself, not only in the panel.chip helper."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "hb.jsonl"
        heartbeat.write(self.path, "feed_events", T, "ok")
        self.con = db.migrate(db.connect())
        for sid, typ, ts, extra in (("1", "TICKET_CREATED", 1000, {}), ("2", "READY_CHECK_PASSED", 1100, {"body_hash": "h0"}), ("3", "BUILD_ENTRY_CHECKED", 1200, {"result": "pass"})):
            env = {"ticket": "1796", "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}
            self.assertEqual(ledger.submit(self.con, env, writer="Builder")["status"], "accepted")

    def test_a_red_ticket_shows_on_the_page_and_a_clear_page_shows_none(self):
        self.assertEqual(panel.pipeline_page(self.path, self.con, JOBS)["red"], [])
        red_marker.send_back(self.con, "1796", 5, {"action": "stop", "moved": False, "count": 3, "last": 3}, 2000, now=2000)
        page = panel.pipeline_page(self.path, self.con, JOBS)
        self.assertEqual(page["red"], [{"ticket": "1796", "chip": panel.RED_CHIP}])
        self.assertEqual(page["jobs"], panel.pipeline_rows(self.path, JOBS))

    def test_re_entry_clears_the_chip_on_the_page(self):
        red_marker.send_back(self.con, "1796", 5, {"action": "stop", "moved": False, "count": 3, "last": 3}, 2000, now=2000)
        red_marker.enter_build(self.con, "1796", 3000, now=3000, result="pass")
        self.assertEqual(panel.pipeline_page(self.path, self.con, JOBS)["red"], [])


if __name__ == "__main__":
    unittest.main()
