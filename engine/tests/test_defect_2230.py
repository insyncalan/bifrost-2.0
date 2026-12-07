"""Row 2230 (plan row N15): the Pipeline page shows "next check" and "dry/live" per row. Plan acceptance: the page JSON has next_check per row.
The page is panel.pipeline_page(path, con, jobs, now=None, modes=None). Its "jobs" key is unchanged (older tests compare it to pipeline_rows exactly);
the new key "schedule" holds ONE row per job, table order: {job, next_check, mode} plus next_check_reason when next_check is None and mode_reason when mode is NOT CHECKED.
panel.schedule_rows(jobs, now, modes) is the pure function behind it.

AP list (for Romanoff to stamp):
AP1  next_check is an int epoch second, strictly after now, from the job's UTC cron "MINUTE HOUR" (fields: *, N, a-b, a-b/s, */s, comma lists) or "HH:MM" (test_ap1_*).
       exact: hourly "7 *" at 2026-11-30 03:57:00 UTC -> 04:07:00 UTC; "59 23" -> 23:59 same day; "0 8,20" at 08:00:00 -> 20:00:00; "03:57" at 03:57:00 -> next day.
AP2  now exactly on a fire time is NOT the next check (strictly after); now with a fraction floors (test_ap2_*).
AP3  schedule unknown (at None or missing, tz not "UTC", junk text, out of range field, overlong, non-str, cfg not a dict) -> next_check None and next_check_reason a non-empty str; never a guess (test_ap3_*).
AP4  now that is not a finite int/float (bool, str, None-like junk, NaN, inf, negative, beyond year 9999) -> every row next_check None with reason; no exception (test_ap4_*).
AP5  mode is 'dry' or 'live' ONLY when the injected modes map says exactly that string for the job; otherwise 'NOT CHECKED' with mode_reason. No modes -> every row NOT CHECKED (the repo holds no live crontab) (test_ap5_*).
AP6  jobs that is not a dict -> [] (never an exception); the page for a hostile heartbeat path (dir, symlink, empty file, missing) still has schedule rows, jobs rows stay NOT CHECKED (test_ap6_*).
AP7  page["jobs"] equals pipeline_rows exactly (unchanged); page["schedule"] has one row per job in table order; the real heartbeat.JOBS table gives an int next_check for every job (test_ap7_*).
AP8  no write: the folder of the heartbeat path is unchanged after the call and the modes map is not mutated (test_ap8_*).
"""
import datetime
import math
import os
import tempfile
import unittest
from pathlib import Path

from bifrost import db, heartbeat, panel

NOW = 1796011020      # 2026-11-30 03:57:00 UTC


def ts(y, mo, d, h, mi):
    return int(datetime.datetime(y, mo, d, h, mi, tzinfo=datetime.timezone.utc).timestamp())


def nc(at, tz="UTC", now=NOW):
    rows = panel.schedule_rows({"j": dict(interval=60, at=at, tz=tz)}, now, None)
    return rows[0]


class Ap1(unittest.TestCase):
    def test_ap1_cron_and_hhmm(self):
        for at, want in [("7 *", ts(2026, 11, 30, 4, 7)), ("59 23", ts(2026, 11, 30, 23, 59)), ("* *", NOW + 60),
                         ("*/10 *", ts(2026, 11, 30, 4, 0)), ("3-58/5 *", ts(2026, 11, 30, 3, 58)), ("0 8,20", ts(2026, 11, 30, 8, 0)),
                         ("03:58", ts(2026, 11, 30, 3, 58)), ("15 0", ts(2026, 12, 1, 0, 15)), ("1-51/10 *", ts(2026, 11, 30, 4, 1))]:
            with self.subTest(at=at):
                r = nc(at)
                self.assertIs(type(r["next_check"]), int)
                self.assertEqual(r["next_check"], want)
                self.assertNotIn("next_check_reason", r)

    def test_ap2_strictly_after_now_and_fraction_floors(self):
        self.assertEqual(nc("03:57")["next_check"], ts(2026, 12, 1, 3, 57))
        self.assertEqual(nc("0 8,20", now=ts(2026, 11, 30, 8, 0))["next_check"], ts(2026, 11, 30, 20, 0))
        self.assertEqual(nc("58 3", now=NOW + 0.9)["next_check"], ts(2026, 11, 30, 3, 58))
        self.assertEqual(nc("57 3", now=NOW + 59.9)["next_check"], ts(2026, 12, 1, 3, 57))


class Ap3(unittest.TestCase):
    def test_ap3_unknown_schedule_is_null_with_reason(self):
        bad = [None, "", " ", "7", "7 * *", "7  *", " 7 *", "7 *\n", "60 *", "* 24", "-1 *", "a b", "5-1 *", "*/0 *", "*/ *", "1,,2 *", "7 *,", "٣ *",
               "1-2-3 *", "*/5/5 *", "7 " + "1," * 5000, "x" * 100000, 7, True, b"7 *", ["7", "*"], {"a": 1}, math.nan, "24:00", "12:60", "1:2:3", "::", "0x1 *"]
        for at in bad:
            with self.subTest(at=at if not isinstance(at, str) else at[:20]):
                r = nc(at)
                self.assertIsNone(r["next_check"])
                self.assertTrue(isinstance(r["next_check_reason"], str) and r["next_check_reason"])
        r = nc("7 *", tz="Asia/Dubai")
        self.assertIsNone(r["next_check"])
        self.assertTrue(r["next_check_reason"])
        self.assertIsNone(nc("7 *", tz=None)["next_check"])

    def test_ap3_cfg_not_a_dict_or_no_at(self):
        for cfg in [None, 7, "7 *", [], dict(interval=60), dict(at="7 *")]:
            with self.subTest(cfg=cfg):
                r = panel.schedule_rows({"j": cfg}, NOW, None)[0]
                self.assertEqual(r["job"], "j")
                self.assertIsNone(r["next_check"])
                self.assertTrue(r["next_check_reason"])


class Ap4(unittest.TestCase):
    def test_ap4_bad_now_fails_closed(self):
        deep = []
        for _ in range(5000):
            deep = [deep]
        for now in [True, False, "1796011020", None, math.nan, math.inf, -math.inf, -1, -10 ** 30, 10 ** 30, 253402300800, 1e300, [], {}, deep, b"1", 1j]:
            with self.subTest(now=repr(now)[:30]):
                rows = panel.schedule_rows({"a": dict(at="7 *", tz="UTC"), "b": dict(at="03:57", tz="UTC")}, now, None)
                self.assertEqual([r["job"] for r in rows], ["a", "b"])
                for r in rows:
                    self.assertIsNone(r["next_check"])
                    self.assertTrue(isinstance(r["next_check_reason"], str) and r["next_check_reason"])

    def test_ap4_good_edges(self):
        self.assertIs(type(nc("* *", now=0)["next_check"]), int)
        self.assertEqual(nc("* *", now=0)["next_check"], 60)
        self.assertEqual(nc("* *", now=float(NOW))["next_check"], NOW + 60)


class Ap5(unittest.TestCase):
    JOBS = {"a": dict(at="7 *", tz="UTC"), "b": dict(at="7 *", tz="UTC"), "c": dict(at="7 *", tz="UTC")}

    def test_ap5_no_modes_is_not_checked(self):
        for modes in [None, {}, [], "dry", 7, True]:
            with self.subTest(modes=modes):
                for r in panel.schedule_rows(self.JOBS, NOW, modes):
                    self.assertEqual(r["mode"], "NOT CHECKED")
                    self.assertTrue(isinstance(r["mode_reason"], str) and r["mode_reason"])

    def test_ap5_only_exact_dry_or_live(self):
        rows = {r["job"]: r for r in panel.schedule_rows(self.JOBS, NOW, {"a": "dry", "b": "live", "c": "LIVE"})}
        self.assertEqual((rows["a"]["mode"], rows["b"]["mode"], rows["c"]["mode"]), ("dry", "live", "NOT CHECKED"))
        self.assertNotIn("mode_reason", rows["a"])
        self.assertNotIn("mode_reason", rows["b"])
        self.assertTrue(rows["c"]["mode_reason"])
        for v in [True, 1, None, "dry ", "Dry", ["dry"], {"dry": 1}, "", b"dry"]:
            with self.subTest(v=v):
                self.assertEqual(panel.schedule_rows(self.JOBS, NOW, {"a": v})[0]["mode"], "NOT CHECKED")


class Page(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.con = db.migrate(db.connect())

    def test_ap6_jobs_not_a_dict(self):
        for jobs in [[], "x", 7, True, [("a", {})]]:
            with self.subTest(jobs=jobs):
                self.assertEqual(panel.schedule_rows(jobs, NOW, None), [])

    def test_ap6_hostile_heartbeat_paths_still_give_schedule(self):
        empty = self.dir / "empty"
        empty.write_text("")
        link = self.dir / "link"
        os.symlink(empty, link)
        for p in [self.dir, link, empty, self.dir / "missing"]:
            with self.subTest(p=str(p.name)):
                page = panel.pipeline_page(p, self.con, None, now=NOW)
                self.assertEqual([r["job"] for r in page["schedule"]], list(heartbeat.JOBS))
                self.assertTrue(all(r["last_ran"] == panel.NC for r in page["jobs"]) or p == empty)

    def test_ap7_page_has_next_check_per_row_and_jobs_unchanged(self):
        p = self.dir / "hb.jsonl"
        heartbeat.write(p, "feed_events", NOW, "ok")
        page = panel.pipeline_page(p, self.con, None, now=NOW + 1)
        self.assertEqual(page["jobs"], panel.pipeline_rows(p))
        self.assertEqual([r["job"] for r in page["schedule"]], list(heartbeat.JOBS))
        for r in page["schedule"]:
            with self.subTest(job=r["job"]):
                self.assertIs(type(r["next_check"]), int)
                self.assertGreater(r["next_check"], NOW + 1)
                self.assertLessEqual(r["next_check"], NOW + 1 + 86400 + 60)
                self.assertEqual(r["mode"], "NOT CHECKED")
        by = {r["job"]: r["next_check"] for r in page["schedule"]}
        self.assertEqual(by["merge_tick_run"], ts(2026, 11, 30, 4, 7))
        self.assertEqual(by["cut_run"], ts(2026, 11, 30, 8, 0))
        self.assertEqual(by["feed_events"], ts(2026, 11, 30, 3, 58))

    def test_ap7_default_page_call_keeps_old_keys(self):
        page = panel.pipeline_page(self.dir / "hb.jsonl", self.con)
        self.assertEqual(set(page), {"jobs", "red", "schedule"})

    def test_ap8_no_write_no_mutation(self):
        modes = {"feed_events": "dry"}
        before = sorted(os.listdir(self.dir))
        panel.pipeline_page(self.dir / "hb.jsonl", self.con, None, now=NOW, modes=modes)
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        self.assertEqual(modes, {"feed_events": "dry"})
        jobs = {"a": dict(at="7 *", tz="UTC")}
        panel.schedule_rows(jobs, NOW, None)
        self.assertEqual(jobs, {"a": dict(at="7 *", tz="UTC")})


if __name__ == "__main__":
    unittest.main()
