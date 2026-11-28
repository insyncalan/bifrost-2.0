"""P9b-07: the shadow file and the drift log rotate by Dubai day, keep every record for RETAIN_DAYS, and never delete to make room (NOT CHECKED line instead).
Fixtures only: temp directories and fixed clocks; no real box, no real cron, no real file sizes.
Run: cd engine && python3 -m unittest tests.test_p9b_log_rotation"""
import datetime
import fcntl
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from bifrost import dume, drift, drift_job, hourly, logrotate
from tests.test_p9b_drift_job import Transport, env
from tests.test_p9b_hourly import Http

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "tools"))
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
H, DAY = 3600, 86400


def day_start(date):
    return int(datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp())


TODAY = "2026-12-20"
NOW = day_start(TODAY) + 12 * H           # 12:00 Dubai on TODAY


def when(days_ago, hours=0):
    return NOW - days_ago * DAY + hours * H


class Rotation(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p9b07-")
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        self.drift, self.shadow = os.path.join(d, "drift.jsonl"), os.path.join(d, "shadow.jsonl")

    def put(self, path, lines, mtime):
        """Write JSON lines (strings are written as they are) and set the last write time."""
        with open(path, "w", encoding="utf-8") as f:
            for x in lines:
                f.write((x if isinstance(x, str) else json.dumps(x, sort_keys=True)) + "\n")
        os.utime(path, (mtime, mtime))

    def drift_line(self, key, ts):
        return {"key": key, "hour": ts // H, "line": "NOT CHECKED: fixture"}

    def names(self):
        return sorted(n for n in os.listdir(self.dir.name) if not n.endswith("rotate-lock"))

    def text(self, name):
        return Path(self.dir.name, name).read_text(encoding="utf-8")

    def all_lines(self):
        return [x for n in self.names() for x in self.text(n).splitlines()]

    def rotate(self, now=NOW, **kw):
        return logrotate.run(self.drift, self.shadow, now, **kw)

    def test_1_a_file_from_today_is_left_as_it_is_and_no_new_file_appears(self):
        self.put(self.drift, [self.drift_line("a", NOW - H)], NOW - H)
        self.put(self.shadow, [{"kind": "RUN", "now": NOW - H, "exit": 0}], NOW - H)
        before = {n: self.text(n) for n in self.names()}
        self.rotate()
        self.assertEqual({n: self.text(n) for n in self.names()}, before)

    def test_2_a_file_last_written_on_an_earlier_dubai_day_is_renamed_whole_with_its_date_and_a_fresh_file_starts(self):
        y = when(1, 2)      # 14:00 Dubai the day before
        old = [{"kind": "RUN", "now": y, "exit": 0}]
        self.put(self.shadow, old, y)
        self.put(self.drift, [self.drift_line("a", y)], y)
        before = self.text("shadow.jsonl")
        self.rotate()
        self.assertEqual(self.text("shadow.jsonl.2026-12-19"), before)
        self.assertEqual(self.text("drift.jsonl.2026-12-19"), json.dumps(self.drift_line("a", y), sort_keys=True) + "\n")
        self.assertEqual((self.text("shadow.jsonl"), self.text("drift.jsonl")), ("", ""))
        # the hourly script does it once per run, before it writes
        os.remove(self.shadow + ".2026-12-19")
        os.remove(self.drift + ".2026-12-19")
        self.put(self.shadow, old, y)
        argv = ["--ledger", os.path.join(self.dir.name, "l.db"), "--drift-log", self.drift, "--shadow", self.shadow, "--state", os.path.join(self.dir.name, "s.json")]
        hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "tok-fixture"}, now=lambda: NOW)
        self.assertEqual(self.text("shadow.jsonl.2026-12-19"), json.dumps(old[0], sort_keys=True) + "\n")
        self.assertEqual([json.loads(x)["now"] for x in self.text("shadow.jsonl").split("\n") if '"RUN"' in x], [NOW])

    def test_3_the_day_edge_is_00_00_dubai_not_00_00_utc(self):
        # 21:00 UTC on 19-12 is 01:00 Dubai on 20-12: the same Dubai day as NOW, but another UTC day
        w = day_start(TODAY) + 1 * H
        self.assertNotEqual(datetime.datetime.fromtimestamp(w, datetime.timezone.utc).date(), datetime.datetime.fromtimestamp(NOW, datetime.timezone.utc).date())
        self.put(self.drift, [self.drift_line("a", w)], w)
        self.rotate()
        self.assertEqual(self.names(), ["drift.jsonl"])
        # 23:59:59 Dubai on 19-12 is before 00:00 Dubai on 20-12 (20:00:00 UTC, still 19-12 in UTC): rotated, named by the Dubai date
        edge = day_start(TODAY)
        self.put(self.drift, [self.drift_line("b", edge - 1)], edge - 1)
        self.rotate(now=edge)
        self.assertEqual(self.names(), ["drift.jsonl", "drift.jsonl.2026-12-19"])

    def test_4_no_record_younger_than_retain_days_is_ever_removed_and_one_older_is_removed_with_its_file(self):
        keep_t = when(logrotate.RETAIN_DAYS, 1)      # 1 hour younger than the limit
        gone_t = when(logrotate.RETAIN_DAYS + 1)
        keep = [self.drift_line("old-but-the-newest-is-young", gone_t), self.drift_line("young", keep_t)]
        self.put(self.drift + ".2026-12-01", keep, keep_t)
        self.put(self.drift + ".2026-11-01", [self.drift_line("gone", gone_t)], gone_t)
        self.put(self.shadow + ".2026-11-01", [{"kind": "RUN", "now": gone_t, "exit": 0}], gone_t)
        self.rotate()
        self.assertEqual(self.names(), ["drift.jsonl.2026-12-01"])      # a file goes whole, by its NEWEST record; the one holding a young record stays whole
        self.assertEqual(len(self.text("drift.jsonl.2026-12-01").splitlines()), 2)

    def test_5_retain_days_below_clean_days_is_refused_at_load(self):
        self.assertGreaterEqual(logrotate.RETAIN_DAYS, drift.CLEAN_DAYS)
        logrotate.check_retain(drift.CLEAN_DAYS)
        with self.assertRaises(ValueError):
            logrotate.check_retain(drift.CLEAN_DAYS - 1)
        with self.assertRaises(ValueError):
            self.rotate(retain_days=drift.CLEAN_DAYS - 1)
        with mock.patch.object(drift, "CLEAN_DAYS", logrotate.RETAIN_DAYS + 1):
            with self.assertRaises(ValueError):
                importlib.reload(logrotate)
        importlib.reload(logrotate)

    def test_6_over_max_bytes_the_current_file_rotates_with_a_suffix_and_every_line_is_in_exactly_one_file(self):
        lines = [self.drift_line("k%d" % i, NOW - H) for i in range(6)]
        self.put(self.drift, lines, NOW - H)
        with mock.patch.object(logrotate, "MAX_BYTES", 100):
            self.rotate()
            self.assertEqual(self.names(), ["drift.jsonl", "drift.jsonl.2026-12-20.1"])
            with open(self.drift, "a", encoding="utf-8") as f:
                f.write(json.dumps(dict(self.drift_line("k6", NOW - H), pad="x" * 120), sort_keys=True) + "\n")
            os.utime(self.drift, (NOW - H, NOW - H))
            self.rotate()
        self.assertEqual(self.names(), ["drift.jsonl", "drift.jsonl.2026-12-20.1", "drift.jsonl.2026-12-20.2"])
        self.assertEqual([json.loads(x)["key"] for x in self.text("drift.jsonl.2026-12-20.1").splitlines()], ["k%d" % i for i in range(6)])
        self.assertEqual(self.text("drift.jsonl"), "")
        self.assertEqual(len(self.all_lines()), 7)

    def test_7_over_the_total_cap_with_nothing_old_enough_deletes_and_cuts_nothing_and_logs_one_not_checked_line_per_dubai_day(self):
        self.put(self.drift + ".2026-12-19", [self.drift_line("a", when(1))], when(1))
        self.put(self.shadow + ".2026-12-18", [{"kind": "RUN", "now": when(2), "exit": 0}], when(2))
        self.put(self.drift, [self.drift_line("b", NOW - H)], NOW - H)
        before = self.all_lines()
        with mock.patch.object(logrotate, "MAX_TOTAL_BYTES", 10):
            self.rotate()
            self.rotate(now=NOW + H)      # the same Dubai day: no second line
            day1 = [l for l in self.all_lines() if "size-cap" in l]
            self.assertEqual([json.loads(l)["line"] for l in day1], ["NOT CHECKED: size cap passed, nothing old enough to remove"])
            self.rotate(now=NOW + DAY)    # the next Dubai day: one more
        self.assertEqual(sorted(json.loads(l)["key"] for l in self.all_lines() if "size-cap" in l), ["not-checked:size-cap:2026-12-20", "not-checked:size-cap:2026-12-21"])
        after = self.all_lines()
        self.assertTrue(all(l in after for l in before))      # nothing deleted, nothing cut
        self.assertEqual(len(after), len(before) + 2)

    def test_8_a_rename_that_fails_is_a_not_checked_line_and_the_run_appends_to_the_old_file(self):
        y = when(1, 2)
        self.put(self.drift, [self.drift_line("a", y)], y)
        self.put(self.shadow, [{"kind": "RUN", "now": y, "exit": 0}], y)
        with mock.patch("bifrost.logrotate.os.rename", side_effect=OSError("denied")):
            self.rotate()
        self.assertEqual(self.names(), ["drift.jsonl", "shadow.jsonl"])      # nothing moved, nothing lost
        got = [json.loads(x) for x in self.text("drift.jsonl").splitlines()]
        self.assertEqual(got[0]["key"], "a")
        bad = [l for l in got[1:] if l["line"].startswith("NOT CHECKED") and "rename" in l["line"]]
        self.assertGreaterEqual(len(bad), 1)
        self.assertTrue(all(l["key"].startswith("not-checked:rotate:") for l in bad))

    def test_9_the_no_ledger_row_alert_is_emitted_once_across_a_rotation(self):
        T0 = 1_795_000_000
        gw = dume.Gateway(os.path.join(self.dir.name, "l.db"), now=lambda: T0, alert=lambda a: None)
        self.addCleanup(gw.close)
        gw.append(env("1712", 1, "TICKET_CREATED", 0))
        out = []
        t = Transport({"1712": {"status": "0", "release": None}, "9999": {"status": "2 Build", "release": "1.4"}}, [])
        drift_job.run_hour(t, gw, self.drift, T0, out.append)
        os.utime(self.drift, (T0, T0))
        logrotate.run(self.drift, self.shadow, T0 + 2 * DAY)      # the log with the key moves to its dated name
        self.assertTrue(any(n.startswith("drift.jsonl.20") for n in self.names()))
        drift_job.run_hour(t, gw, self.drift, T0 + 2 * DAY, out.append)
        self.assertEqual([a["ticket"] for a in out if a.get("kind") == "ALERT"], ["9999"])

    def test_10_log_keys_and_a_retry_of_the_same_hour_still_log_and_order_nothing_twice_across_files(self):
        self.put(self.drift + ".2026-12-19", [self.drift_line("x", when(1))], when(1))
        self.put(self.drift, [self.drift_line("y", NOW - H)], NOW - H)
        self.assertEqual(drift_job._log_keys(self.drift), {"x", "y"})
        t0 = 1_795_000_000
        self.assertEqual(drift_job.compare_hour({"1": "2"}, {"1": "3"}, self.drift, t0), 1)
        os.utime(self.drift, (t0, t0))
        logrotate.run(self.drift, self.shadow, t0 + 2 * DAY)
        self.assertEqual(drift_job.compare_hour({"1": "2"}, {"1": "3"}, self.drift, t0), 0)      # the retry after the rotation logs nothing
        keys = [json.loads(x)["key"] for x in self.all_lines()]
        self.assertEqual(len(keys), len(set(keys)))

    def _seven_days(self):
        first = day_start("2026-12-01")
        runs = [{"now": first + h * H + 420, "exit": 0} for h in range(7 * 24)]
        drift_lines = [{"key": "d3", "hour": (first + 2 * DAY + 5 * H) // H, "explained": True, "kind": "status", "reason": "r"},
                       {"key": "d5", "hour": (first + 4 * DAY + 5 * H) // H, "explained": False, "kind": "status", "reason": "r"},
                       {"key": "n6", "hour": (first + 5 * DAY + 5 * H) // H, "line": "NOT CHECKED: fixture"}]
        return first, runs, drift_lines

    def _check(self, drift_path, runs_path):
        import clean_days_check
        out = io.StringIO()
        with redirect_stdout(out):
            code = clean_days_check.main(["--drift-log", drift_path, "--runs", runs_path, "--until", "2026-12-07"])
        return code, out.getvalue()

    def test_11_clean_days_check_over_the_rotated_files_gives_the_same_seven_day_lines_as_one_file_holding_all_of_them(self):
        first, runs, dl = self._seven_days()
        one = os.path.join(self.dir.name, "one")
        os.makedirs(one)
        self.put(os.path.join(one, "drift.jsonl"), dl, NOW)
        self.put(os.path.join(one, "runs.jsonl"), runs, NOW)
        self.put(self.drift + ".2026-12-03", dl[:1], NOW)
        self.put(self.drift + ".2026-12-05", dl[1:2], NOW)
        self.put(self.drift, dl[2:], NOW)
        self.put(os.path.join(self.dir.name, "runs.jsonl"), runs, NOW)
        want = self._check(os.path.join(one, "drift.jsonl"), os.path.join(one, "runs.jsonl"))
        got = self._check(self.drift, os.path.join(self.dir.name, "runs.jsonl"))
        self.assertEqual(got, want)
        rows = [json.loads(x) for x in got[1].splitlines()]
        self.assertEqual([(r["diffs"], r["unexplained"], r["not_checked"]) for r in rows][2:6], [(1, 0, 0), (0, 0, 0), (1, 1, 0), (0, 0, 1)])

    def test_12_run_records_in_the_rotated_shadow_files_still_count_24_runs_a_day(self):
        first, runs, _ = self._seven_days()
        for i in range(0, 7):      # one rotated shadow file a day, the last day in the current file
            day = [r for r in runs if first + i * DAY <= r["now"] < first + (i + 1) * DAY]
            name = self.shadow if i == 6 else self.shadow + "." + (datetime.date(2026, 12, 1) + datetime.timedelta(days=i)).isoformat()
            self.put(name, day, NOW)
        self.put(self.drift, [], NOW)
        code, out = self._check(self.drift, self.shadow)
        self.assertEqual((code, [json.loads(x)["runs"] for x in out.splitlines()]), (0, [24] * 7))

    def test_13_a_torn_last_line_in_a_rotated_file_stays_one_unreadable_line_and_the_next_file_parses(self):
        torn = '{"kind": "RUN", "now": 17950'
        with open(self.shadow + ".2026-12-19", "w", encoding="utf-8") as f:      # a crash: no newline after the last line
            f.write(json.dumps({"kind": "RUN", "now": 1, "exit": 0}) + "\n" + torn)
        self.put(self.shadow, [{"kind": "RUN", "now": 2, "exit": 0}], NOW)
        got = logrotate.read_lines(self.shadow)
        bad = []
        for x in got:
            try:
                json.loads(x)
            except ValueError:
                bad.append(x)
        self.assertEqual((bad, len(got)), ([torn], 3))
        self.assertEqual(json.loads(got[-1])["now"], 2)
        self.assertEqual(self.text("shadow.jsonl.2026-12-19").splitlines()[-1], torn)      # kept exactly as it is

    def test_14_two_runs_started_together_do_not_both_rotate(self):
        y = when(1, 2)
        self.put(self.drift, [self.drift_line("a", y)], y)
        with open(logrotate.lock_path(self.drift), "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)      # the first run is rotating
            self.rotate()
            self.assertEqual(self.names(), ["drift.jsonl"])      # the second does nothing
        self.rotate()
        self.assertIn("drift.jsonl.2026-12-19", self.names())

    def test_15_neighbours_green_unchanged(self):
        sink = (ENGINE / "bifrost" / "shadow_sink.py").read_text(encoding="utf-8")
        self.assertNotIn("no size cap", sink)      # the LIMIT line is replaced by the rule it now follows
        suite = unittest.defaultTestLoader.loadTestsFromNames(["tests.test_p9b_shadow_sink", "tests.test_p9b_drift_job", "tests.test_p9b_drift_job_exact",
                                                               "tests.test_p9b_hourly", "tests.test_p9b_drift", "tests.test_p11_clean_days", "tests.test_a1_24_runs"])
        res = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
        self.assertTrue(res.wasSuccessful(), [str(f[0]) for f in res.failures + res.errors])

    def test_16_the_three_limits_are_named_in_one_place_and_said_not_measured(self):
        for name in ("RETAIN_DAYS", "MAX_BYTES", "MAX_TOTAL_BYTES"):
            self.assertTrue(hasattr(logrotate, name), name)
        self.assertIn("not measured", logrotate.__doc__)
        self.assertIn("not measured", (ENGINE / "bifrost" / "shadow_sink.py").read_text(encoding="utf-8"))
        self.assertIn("not measured", (ENGINE.parent / "docs" / "p9b-hourly-install.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
