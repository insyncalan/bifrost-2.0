"""Row 2230 (plan row N15): the Pipeline page row of a job also shows next_check, mode (dry/live) and overdue.
pipeline_rows(path, jobs, now=None) adds three keys to EVERY row; the four old row keys and the page keys {jobs, red} are unchanged.
The clock is injected (now); mode comes only from the job's own beat (heartbeat.write(..., mode=)). Everything here uses tmp dirs; nothing touches a live heartbeat."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bifrost import db, heartbeat, panel

T = 1796011020      # 2026-11-30 03:57:00 UTC = 07:57 Dubai
NCW = "NOT CHECKED"
NEW = {"next_check", "mode", "overdue"}
OLD = {"job", "last_ran", "last_result", "scheduled_dubai"}


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.path = self.dir / "hb.jsonl"

    def raw(self, *lines):
        self.path.write_text("".join((l if isinstance(l, str) else json.dumps(l)) + "\n" for l in lines))

    def rows(self, jobs, now):
        return {r["job"]: r for r in panel.pipeline_rows(self.path, jobs, now=now)}


class Ap1(Base):
    def test_every_row_has_next_check_from_the_jobs_own_interval(self):
        jobs = {"every_min": dict(interval=60, at=None, tz="UTC"), "daily_0357": dict(interval=86400, at="03:57", tz="UTC"), "daily_2359": dict(interval=86400, at="59 23", tz="UTC")}
        for j in jobs:
            heartbeat.write(self.path, j, T, "ok")
        r = self.rows(jobs, T + 10)
        self.assertEqual(r["every_min"]["next_check"], "2026-11-30 07:58")      # last_ran + 60 s, Dubai
        self.assertEqual(r["daily_0357"]["next_check"], "2026-12-01 07:57")      # next 03:57 UTC after now = Dubai next day
        self.assertEqual(r["daily_2359"]["next_check"], "2026-12-01 03:59")      # 23:59 UTC = 03:59 Dubai next day
        for x in r.values():
            self.assertTrue(NEW <= set(x))
        # the value follows the injected clock, not the real one
        self.assertEqual(self.rows(jobs, T + 86400 + 10)["daily_0357"]["next_check"], "2026-12-02 07:57")
        self.assertEqual(self.rows(jobs, T + 10)["daily_0357"]["next_check"], "2026-12-01 07:57")

    def test_the_real_job_table_gives_a_time_for_every_job(self):
        for j in heartbeat.JOBS:
            heartbeat.write(self.path, j, T, "ok")
        for j, x in self.rows(None, T + 10).items():
            with self.subTest(job=j):
                self.assertRegex(x["next_check"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")


class Ap2(Base):
    def test_a_job_with_no_beat_or_a_bad_interval_has_next_check_not_checked(self):
        bad = {"no_beat": dict(interval=60, at=None, tz="UTC"), "zero": dict(interval=0, at=None, tz="UTC"), "neg": dict(interval=-5, at=None, tz="UTC"),
               "bool": dict(interval=True, at=None, tz="UTC"), "str": dict(interval="60", at=None, tz="UTC"), "float": dict(interval=1.5, at=None, tz="UTC"),
               "huge": dict(interval=10 ** 30, at=None, tz="UTC"), "none": dict(interval=None, at=None, tz="UTC"),
               "bad_at": dict(interval=86400, at="not a time", tz="UTC"), "bad_at2": dict(interval=86400, at="61 25", tz="UTC"), "bad_at3": dict(interval=86400, at="7 *\n", tz="UTC"),
               "bad_at_type": dict(interval=86400, at=7, tz="UTC"), "not_dict": 60, "other_tz": dict(interval=86400, at="03:57", tz="Asia/Dubai")}
        for j in bad:
            if j != "no_beat":
                heartbeat.write(self.path, j, T, "ok")
        r = self.rows(bad, T + 10)
        self.assertEqual(list(r), list(bad))
        for j, x in r.items():
            with self.subTest(job=j):
                self.assertEqual(x["next_check"], NCW)
                self.assertIsNone(x["overdue"])

    def test_a_bad_clock_makes_every_next_check_not_checked(self):
        heartbeat.write(self.path, "feed_events", T, "ok")
        for now in (True, float("nan"), float("inf"), -1, "x", None.__class__, 10 ** 30):
            with self.subTest(now=repr(now)):
                x = panel.pipeline_rows(self.path, {"feed_events": dict(interval=60, at=None, tz="UTC")}, now=now)[0]
                self.assertEqual(x["next_check"], NCW)
                self.assertEqual(x["last_result"], "ok")


class Ap3(Base):
    def test_every_row_has_dry_or_live_or_not_checked(self):
        jobs = {j: dict(interval=60, at=None, tz="UTC") for j in ("a", "b", "c", "d", "e", "f", "g", "h")}
        heartbeat.write(self.path, "a", T, "ok", mode="dry")
        heartbeat.write(self.path, "b", T, "ok", mode="live")
        self.raw(*[json.loads(l) for l in self.path.read_text().splitlines()], dict(job="c", ts=T, result="ok"), dict(job="d", ts=T, result="ok", mode="maybe"),
                 dict(job="e", ts=T, result="ok", mode=True), dict(job="f", ts=T, result="ok", mode="DRY"), dict(job="g", ts=T, result="ok", mode=None))
        r = self.rows(jobs, T + 10)
        self.assertEqual([r[j]["mode"] for j in "ab"], ["dry", "live"])
        for j in "cdefgh":      # no mode, odd mode, wrong case, no beat at all: never a default
            with self.subTest(job=j):
                self.assertEqual(r[j]["mode"], NCW)

    def test_the_newest_beat_decides_the_mode(self):
        heartbeat.write(self.path, "a", T, "ok", mode="live")
        heartbeat.write(self.path, "a", T + 60, "ok", mode="dry")
        self.assertEqual(self.rows({"a": dict(interval=60, at=None, tz="UTC")}, T + 70)["a"]["mode"], "dry")

    def test_write_keeps_the_old_line_and_refuses_a_bad_mode(self):
        heartbeat.write(self.path, "a", T, "ok")
        self.assertEqual(self.path.read_text(), '{"job": "a", "result": "ok", "ts": %d}\n' % T)
        for m in ("maybe", True, 1, ""):
            with self.subTest(mode=m), self.assertRaises(ValueError):
                heartbeat.write(self.path, "a", T, "ok", mode=m)
        self.assertEqual(len(self.path.read_text().splitlines()), 1)


class Ap4(Base):
    def test_an_overdue_job_is_shown_overdue_not_hidden(self):
        jobs = {"fast": dict(interval=60, at=None, tz="UTC"), "daily": dict(interval=86400, at="58 3", tz="UTC")}
        for j in jobs:
            heartbeat.write(self.path, j, T, "ok")
        r = self.rows(jobs, T + 121)      # more than 2 intervals of 60 s
        self.assertEqual(r["fast"]["next_check"], "2026-11-30 07:58")      # the time it was due, in the past
        self.assertEqual(r["fast"]["overdue"], "overdue")
        self.assertIsNone(r["daily"]["overdue"])
        r = self.rows(jobs, T + 120)      # exactly 2 intervals is not more than
        self.assertIsNone(r["fast"]["overdue"])
        self.assertEqual(r["fast"]["next_check"], "2026-11-30 07:58")
        r = self.rows(jobs, T + 3 * 86400)
        self.assertEqual(r["daily"]["overdue"], "overdue")
        self.assertEqual(r["daily"]["next_check"], "2026-11-30 07:58")      # the 03:58 UTC fire after the last run, not a future time


class Ap5(Base):
    JOBS = {"feed_events": dict(interval=60, at=None, tz="UTC", schedule="every minute"), "shadow_daily": dict(interval=86400, at="03:57", tz="UTC", schedule="daily"),
            "never_ran": dict(interval=86400, at=None, tz="UTC", schedule="daily")}

    def test_the_old_keys_and_the_page_shape_are_unchanged(self):
        heartbeat.write(self.path, "feed_events", T, "ok")
        heartbeat.write(self.path, "shadow_daily", T, "fail")
        rows = panel.pipeline_rows(self.path, self.JOBS, now=T + 10)
        old = [{k: x[k] for k in OLD} for x in rows]
        self.assertEqual(old, [dict(job="feed_events", last_ran="2026-11-30 07:57", last_result="ok", scheduled_dubai=panel.NC),
                               dict(job="shadow_daily", last_ran="2026-11-30 07:57", last_result="fail", scheduled_dubai="07:57"),
                               dict(job="never_ran", last_ran=panel.NC, last_result=panel.NC, scheduled_dubai=panel.NC)])
        for x in rows:
            self.assertEqual(set(x), OLD | NEW)
        con = db.migrate(db.connect())
        page = panel.pipeline_page(self.path, con, self.JOBS, now=T + 10)
        self.assertEqual(set(page), {"jobs", "red"})
        self.assertEqual(page["jobs"], rows)
        self.assertEqual(page["red"], [])
        self.assertEqual(set(panel.pipeline_page(self.path, con, self.JOBS)), {"jobs", "red"})      # now is optional


class Ap6(Base):
    JOBS = {"feed_events": dict(interval=60, at=None, tz="UTC"), "shadow_daily": dict(interval=86400, at="03:57", tz="UTC")}

    def test_the_page_reads_only_and_a_corrupt_beat_file_is_not_checked(self):
        heartbeat.write(self.path, "feed_events", T, "ok", mode="live")
        before, listing = self.path.read_bytes(), sorted(os.listdir(self.dir))
        with mock.patch.object(heartbeat, "write", side_effect=AssertionError("write called")):
            self.assertEqual(self.rows(self.JOBS, T + 10)["feed_events"]["mode"], "live")
            panel.pipeline_page(self.path, db.migrate(db.connect()), self.JOBS, now=T + 10)
        self.assertEqual((self.path.read_bytes(), sorted(os.listdir(self.dir))), (before, listing))
        missing = self.dir / "nothing.jsonl"
        self.assertEqual({x["next_check"] for x in panel.pipeline_rows(missing, self.JOBS, now=T)}, {NCW})
        self.assertFalse(missing.exists())      # no file is created
        traps = {}
        traps["bad_utf8"] = self.dir / "bad.jsonl"
        traps["bad_utf8"].write_bytes(b'\xff\xfe{"job": "feed_events"}\n')
        traps["dir"] = self.dir / "adir"
        traps["dir"].mkdir()
        traps["empty"] = self.dir / "empty.jsonl"
        traps["empty"].write_bytes(b"")
        traps["dangling"] = self.dir / "dangle.jsonl"
        traps["dangling"].symlink_to(self.dir / "gone")
        traps["deep"] = self.dir / "deep.jsonl"
        traps["deep"].write_text("[" * 5000 + "\n")
        traps["list_job"] = self.dir / "listjob.jsonl"
        traps["list_job"].write_text(json.dumps(dict(job=["x"], ts=T, result="ok")) + "\n")
        for name, p in traps.items():
            with self.subTest(trap=name):
                rows = panel.pipeline_rows(p, self.JOBS, now=T + 10)
                self.assertEqual([x["job"] for x in rows], list(self.JOBS))
                for x in rows:
                    self.assertEqual((x["next_check"], x["mode"], x["overdue"]), (NCW, NCW, None))
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(listing + ["adir", "bad.jsonl", "dangle.jsonl", "deep.jsonl", "empty.jsonl", "listjob.jsonl"]))      # only the traps made here; the code created nothing


class Ap7(Base):
    J = {"feed_events": dict(interval=60, at=None, tz="UTC")}

    def test_hostile_beat_values_are_not_checked_without_a_crash(self):
        for name, ts in (("bool", True), ("negative", -1), ("string", "abc"), ("big", 10 ** 30)):
            with self.subTest(ts=name):
                self.raw(dict(job="feed_events", ts=ts, result="ok", mode="live"))
                x = panel.pipeline_rows(self.path, self.J, now=T + 10)[0]
                self.assertEqual((x["next_check"], x["mode"], x["overdue"]), (NCW, NCW, None))
        with self.subTest(result="100000 chars"):
            self.raw(dict(job="feed_events", ts=T, result="x" * 100000, mode="live"))
            x = panel.pipeline_rows(self.path, self.J, now=T + 10)[0]
            self.assertEqual((x["next_check"], x["mode"], x["overdue"]), (NCW, NCW, None))
        with self.subTest(job="newline in the table name"):
            jobs = {"feed\nevents": dict(interval=60, at=None, tz="UTC")}
            self.raw(dict(job="feed\nevents", ts=T, result="ok", mode="live"))
            x = panel.pipeline_rows(self.path, jobs, now=T + 10)[0]
            self.assertEqual((x["next_check"], x["mode"], x["overdue"]), (NCW, NCW, None))
        with self.subTest(job="newline in a beat name"):
            self.raw(dict(job="feed\nevents", ts=T, result="ok", mode="live"))      # no row of the table: the real row has no beat
            x = panel.pipeline_rows(self.path, self.J, now=T + 10)[0]
            self.assertEqual((x["next_check"], x["mode"]), (NCW, NCW))


if __name__ == "__main__":
    unittest.main()
