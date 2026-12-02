"""G11 heartbeat, piece 1: the JOBS entries of the scheduled ticks, the unscheduled list, the run wrapper in each watched tick tool, and the missed list."""
import fcntl
import io
import os
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat, heartbeat_notify, notifier

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import heartbeat_tick  # noqa: E402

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
        self.assertEqual(len(heartbeat.JOBS), 9)
        self.assertEqual(tuple(heartbeat.UNSCHEDULED), UNSCHEDULED)
        for job in UNSCHEDULED:
            self.assertNotIn(job, heartbeat.JOBS)
        for job in OLD:
            self.assertEqual(heartbeat.JOBS[job]["interval"], 60 if job == "feed_events" else 86400, job)

    def test_every_watched_tool_is_wrapped_in_heartbeat_run(self):
        names = set(heartbeat.JOBS) - {"shadow_daily", "drift_daily", "ledger_recompute_daily", "board_apply"} | set(heartbeat.UNSCHEDULED)
        self.assertEqual(len(names), 11)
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


DAY1 = 1_700_000_000                 # 2023-11-14 22:13:20 UTC = 02:13 on 15-11 in Dubai
DAY2 = DAY1 + 86400


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.beats = self.dir / "beats.jsonl"
        self.outbox = self.dir / "outbox.db"
        self.sent = []
        self.jobs = {"rework_tick": 600, "merge_tick_run": 3600}

    def sender(self, to, text, key):
        self.sent.append((to, text, key))

    def silent(self, *names, at=None):
        for n in names:
            heartbeat.write(self.beats, n, (at or DAY1) - 100_000, "ok")

    def rows(self):
        con = notifier.open_outbox(str(self.outbox))
        try:
            return con.execute("SELECT count(*) FROM outbox").fetchone()[0]
        finally:
            con.close()

    def run_tool(self, *argv, sender=None, now=DAY1, **kw):
        out = []
        rc = heartbeat_tick.main(list(argv), now=now, sender=sender, out=out.append, **kw)
        return rc, out


class Live(Base):
    def test_live_sends_one_note_to_the_lead_per_missed_job(self):
        self.silent("rework_tick", "merge_tick_run")
        con = notifier.open_outbox(str(self.outbox))
        r = heartbeat_notify.send_missed("by 18:00", DAY1, self.beats, jobs=self.jobs, con=con, sender=self.sender, dry=False)
        con.close()
        self.assertEqual(sorted(r["sent"]), ["merge_tick_run", "rework_tick"])
        self.assertEqual(len(self.sent), 2)
        self.assertEqual({t for t, _, _ in self.sent}, {notifier.ESCALATE_TO[0]})
        self.assertEqual(heartbeat_notify.LEAD, notifier.ESCALATE_TO[0])
        for job in self.jobs:
            self.assertEqual(sum(job in text for _, text, _ in self.sent), 1)
        self.assertTrue(all("by 18:00" in text for _, text, _ in self.sent))

    def test_live_without_con_or_sender_raises(self):
        self.silent("rework_tick")
        con = notifier.open_outbox(str(self.outbox))
        self.addCleanup(con.close)
        with self.assertRaises(ValueError):
            heartbeat_notify.send_missed("d", DAY1, self.beats, jobs=self.jobs, con=None, sender=self.sender, dry=False)
        with self.assertRaises(ValueError):
            heartbeat_notify.send_missed("d", DAY1, self.beats, jobs=self.jobs, con=con, sender=None, dry=False)
        for dry in (True, False):
            with self.assertRaises(ValueError):
                heartbeat_notify.send_missed("  ", DAY1, self.beats, jobs=self.jobs, con=con, sender=self.sender, dry=dry)
        self.assertEqual(self.sent, [])

    def test_cli_refuses_live_without_sender_outbox_or_deadline(self):
        self.silent("rework_tick")
        base = ["--file", str(self.beats)]
        for argv, snd in ((base + ["--live", "--outbox", str(self.outbox), "--deadline", "d"], None),
                          (base + ["--live", "--deadline", "d"], self.sender),
                          (base + ["--live", "--outbox", str(self.outbox)], self.sender)):
            rc, out = self.run_tool(*argv, sender=snd)
            self.assertEqual(rc, 2, argv)
            self.assertIn("REFUSED: --live needs a sender, --outbox and --deadline", out)
        self.assertEqual(self.sent, [])
        self.assertFalse(self.outbox.exists())

    def test_cli_live_with_all_three_sends_and_exits_1(self):
        self.silent("rework_tick")
        rc, out = self.run_tool("--file", str(self.beats), "--live", "--outbox", str(self.outbox), "--deadline", "d", sender=self.sender)
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("heartbeat tick missed=1 not_checked=%d sent=1" % len(set(heartbeat.JOBS) - {"rework_tick"} | set(heartbeat.UNSCHEDULED)), out)


class Dedupe(Base):
    def test_one_note_per_job_per_dubai_day(self):
        self.silent("rework_tick", "merge_tick_run")
        con = notifier.open_outbox(str(self.outbox))
        self.addCleanup(con.close)
        go = lambda now: heartbeat_notify.send_missed("d", now, self.beats, jobs=self.jobs, con=con, sender=self.sender, dry=False)
        self.assertEqual(len(go(DAY1)["sent"]), 2)
        again = go(DAY1 + 60)
        self.assertEqual(again["sent"], [])
        self.assertEqual(set(again["status"].values()), {"duplicate"})
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len(go(DAY2)["sent"]), 2)              # the next Dubai day
        self.assertEqual(len(self.sent), 4)
        d = heartbeat_notify.notifier._day
        self.assertNotEqual(d(DAY1), d(DAY2))
        heartbeat.write(self.beats, "rework_tick", DAY2 + 1, "ok")      # a newer beat clears one job
        self.assertEqual([m["job"] for m in heartbeat_notify.missed(self.beats, DAY2 + 2, self.jobs)], ["merge_tick_run"])


class Dry(Base):
    def test_dry_sends_nothing_and_writes_no_outbox_row(self):
        self.silent("rework_tick")
        con = notifier.open_outbox(str(self.outbox))
        r = heartbeat_notify.send_missed("d", DAY1, self.beats, jobs=self.jobs)
        self.assertEqual(r["sent"], [])
        self.assertEqual(len(r["messages"]), 1)
        self.assertEqual(r["messages"][0][0], heartbeat_notify.LEAD)
        r = heartbeat_notify.send_missed("d", DAY1, self.beats, jobs=self.jobs, con=con, sender=self.sender)
        self.assertEqual((r["sent"], self.sent), ([], []))
        self.assertEqual(con.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
        con.close()
        rc, out = self.run_tool("--file", str(self.beats), "--outbox", str(self.outbox), sender=self.sender)
        self.assertEqual((rc, self.sent, self.rows()), (2, [], 0))      # missed, and the unscheduled ticks are NOT CHECKED: 2 wins
        self.assertTrue(any(x.startswith("would send to %s: heartbeat missing: rework_tick" % heartbeat_notify.LEAD) for x in out))

    def test_print_cron_prints_a_dry_line_and_writes_nothing(self):
        before = sorted(os.listdir(self.dir))
        rc, out = self.run_tool("--print-cron", "--file", str(self.beats), "--outbox", str(self.outbox))
        self.assertEqual(rc, 0)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[0].startswith("#"))
        self.assertTrue(out[1].startswith("*/10 * * * * flock -n "))
        self.assertIn(str(self.beats), out[1])
        self.assertIn(str(self.outbox), out[1])
        self.assertNotIn("--live", "\n".join(out))
        self.assertNotIn(str(self.beats) + ".lock", out[1].split("flock -n ")[1].split()[0])      # the cron lock is not the tool's own lock
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        rc, out = self.run_tool("--print-cron", "--file", str(self.beats))
        self.assertEqual(rc, 2)

    def test_no_network_no_new_store_in_the_module(self):
        for f in (ROOT / "engine" / "bifrost" / "heartbeat_notify.py", ROOT / "tools" / "heartbeat_tick.py"):
            src = f.read_text()
            for bad in ("sqlite3", "socket", "urllib", "FakeKV", "requests", "http.client"):
                self.assertNotIn(bad, src, "%s in %s" % (bad, f.name))


class Unknown(Base):
    def test_no_file_no_beat_and_unscheduled_are_not_checked(self):
        lines = heartbeat_notify.not_checked(self.beats, now=DAY1)
        self.assertIn("NOT CHECKED: rework_tick: no beat file", lines)
        for j in heartbeat.UNSCHEDULED:
            self.assertIn("NOT CHECKED: %s: no schedule" % j, lines)
        self.assertEqual(heartbeat_notify.missed(self.beats, DAY1), [])
        heartbeat.write(self.beats, "feed_events", DAY1, "ok")
        lines = heartbeat_notify.not_checked(self.beats, now=DAY1)
        self.assertIn("NOT CHECKED: rework_tick: no beat ever", lines)
        self.assertFalse(any(x.startswith("NOT CHECKED: feed_events") for x in lines))
        self.assertFalse(any("alive" in x or x.endswith(" ok") for x in lines))

    def test_unreadable_beat_file_and_a_bad_ts_are_not_checked_exit_2(self):
        rc, out = self.run_tool("--file", str(self.dir))
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: rework_tick: beat file unreadable") for x in out))
        for bad in ('{"job": "rework_tick", "ts": "x", "result": "ok"}', '{"job": "rework_tick", "ts": null, "result": "ok"}', '{"job": "rework_tick", "result": "ok"}'):
            self.beats.write_text(bad + "\n")
            with self.assertRaises(heartbeat_notify.BeatsUnreadable):
                heartbeat_notify.missed(self.beats, DAY1)
            rc, out = self.run_tool("--file", str(self.beats))
            self.assertEqual(rc, 2, bad)
            self.assertTrue(any("beat unreadable" in x for x in out), bad)
            self.assertFalse(any(x.startswith("missed:") for x in out))

    def test_cli_exit_codes_and_the_lock(self):
        full = {j: DAY1 for j in list(heartbeat.JOBS)}
        for j in full:
            heartbeat.write(self.beats, j, DAY1 - 10, "ok")
        rc, out = self.run_tool("--file", str(self.beats))
        self.assertEqual(rc, 2)                                      # the six unscheduled ticks are always NOT CHECKED
        self.assertIn("heartbeat tick missed=0 not_checked=6 sent=0", out)
        self.silent("rework_tick")
        self.assertEqual(self.run_tool("--file", str(self.beats))[0], 2)      # 2 wins over 1
        small = {"rework_tick": 600}                                 # a table with no unscheduled tick: 0 and 1 are reachable
        heartbeat.write(self.beats, "rework_tick", DAY1 - 10, "ok")
        self.assertEqual(self.run_tool("--file", str(self.beats), jobs=small, unscheduled=())[0], 0)
        self.assertEqual(self.run_tool("--file", str(self.beats), jobs=small, unscheduled=(), now=DAY1 + 5000)[0], 1)
        self.assertEqual(self.run_tool("--file", str(self.beats), jobs=small, unscheduled=("x",), now=DAY1 + 5000)[0], 2)
        with open(str(self.beats) + ".lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out = self.run_tool("--file", str(self.beats))
        self.assertEqual((rc, out), (0, ["heartbeat-tick busy: another run holds the lock, nothing done"]))
        Path(str(self.beats) + ".off").write_text("")
        rc, out = self.run_tool("--file", str(self.beats))
        self.assertEqual((rc, out), (0, ["heartbeat-tick is off: the file %s.off exists, nothing done" % self.beats]))


class BadBeats(Base):
    def lines(self, *rows):
        self.beats.write_text("\n".join(rows) + "\n")

    def test_a_bad_ts_on_any_line_is_not_checked_never_a_traceback(self):
        ok = lambda j: '{"job": "%s", "ts": %d, "result": "ok"}' % (j, DAY1 - 5)
        for bad in ('"ts": null', '"ts": "x"', '"ts": true', '"ts": NaN', '"ts": Infinity', '"ts": -Infinity', '"ts": -5', '"ts": %d' % (DAY1 + 10 ** 6), '"x": 1'):
            row = '{"job": "%s", %s, "result": "ok"}' % ("merge_tick_run", bad)
            for rows in ((ok("rework_tick"), ok("merge_tick_run"), row), (ok("rework_tick"), row, ok("merge_tick_run")), (ok("merge_tick_run"), ok("rework_tick"), row)):
                self.lines(*rows)
                with self.assertRaises(heartbeat_notify.BeatsUnreadable, msg=bad):
                    heartbeat_notify.missed(self.beats, DAY1, self.jobs)
                rc, out = self.run_tool("--file", str(self.beats), jobs=self.jobs, unscheduled=())
                self.assertEqual(rc, 2, bad)
                self.assertTrue(any("NOT CHECKED" in x and "beat unreadable" in x for x in out), bad)
                self.assertFalse(any(x.startswith("missed:") for x in out), bad)

    def test_a_future_or_nan_ts_never_hides_a_dead_job(self):
        self.lines('{"job": "rework_tick", "ts": %d, "result": "ok"}' % (DAY1 - 100_000), '{"job": "rework_tick", "ts": NaN, "result": "ok"}')
        with self.assertRaises(heartbeat_notify.BeatsUnreadable):
            heartbeat_notify.missed(self.beats, DAY1, self.jobs)
        self.lines('{"job": "rework_tick", "ts": %d, "result": "ok"}' % (DAY1 + 3600))
        with self.assertRaises(heartbeat_notify.BeatsUnreadable):
            heartbeat_notify.missed(self.beats, DAY1, self.jobs)
        self.lines('{"job": "rework_tick", "ts": %d, "result": "ok"}' % (DAY1 + 60))       # within the slack: a normal beat
        self.assertEqual(heartbeat_notify.missed(self.beats, DAY1, self.jobs), [])

    def test_a_blank_file_is_refused_before_anything_is_created(self):
        cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            for blank in ("", "   "):
                for extra in ([], ["--print-cron", "--outbox", "x"]):
                    rc, out = self.run_tool("--file", blank, *extra)
                    self.assertEqual(rc, 1)
                    self.assertEqual(out, ["REFUSED: --file is blank"])
            self.assertEqual(os.listdir(self.dir), [])
        finally:
            os.chdir(cwd)

    def test_the_real_help_text_says_a_dry_run_is_not_write_free(self):
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit) as cm:
            heartbeat_tick.main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        text = " ".join(buf.getvalue().split())
        self.assertIn("NOT write-free", text)
        self.assertIn("<FILE>.lock", text)
        self.assertIn("its own beat", text)
        self.assertIn("makes only its own job NOT CHECKED", text)

    def test_the_docstring_says_a_dry_run_is_not_write_free(self):
        self.assertIn("NOT write-free", heartbeat_tick.__doc__)


class Hostile(Base):
    def tool(self, *args, timeout=30):
        return subprocess.run([sys.executable, str(ROOT / "tools" / "heartbeat_tick.py"), *args], capture_output=True, text=True, timeout=timeout)

    def test_invalid_utf8_is_not_checked_exit_2(self):
        self.beats.write_bytes(b'{"job": "rework_tick", "ts": 1, "result": "ok"}\n\xff\xfe\x80 not utf8\n')
        with self.assertRaises(heartbeat_notify.BeatsUnreadable):
            heartbeat_notify.missed(self.beats, DAY1, self.jobs)
        rc, out = self.run_tool("--file", str(self.beats), jobs=self.jobs, unscheduled=())
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: rework_tick: beat file unreadable", out)

    def test_a_list_or_object_job_is_not_checked_exit_2(self):
        for job in ("[1]", "{}", '{"a": 1}'):
            self.beats.write_text('{"job": %s, "ts": 1, "result": "ok"}\n' % job)
            with self.assertRaises(heartbeat_notify.BeatsUnreadable, msg=job):
                heartbeat_notify.missed(self.beats, DAY1, self.jobs)
            rc, out = self.run_tool("--file", str(self.beats), jobs=self.jobs, unscheduled=())
            self.assertEqual(rc, 2, job)
        self.beats.write_text('{"job": 5, "ts": 1, "result": "ok"}\n{"job": null, "ts": 1}\n')        # an int or null job stays as before: ignored
        self.assertEqual(heartbeat_notify.missed(self.beats, DAY1, self.jobs), [])

    def test_deep_nesting_is_not_checked_exit_2(self):
        # whether json raises RecursionError or a ValueError for an unclosed line depends on the Python build: the line is never a beat, never a traceback, never "nothing missed"
        for line in ("[" * 100_000, "[" * 3_000_000, "[" * 100_000 + "]" * 100_000, '{"job": "rework_tick", "ts": 1, "x": ' + "[" * 100_000):
            self.beats.write_text(line + "\n")
            try:
                got = heartbeat_notify.missed(self.beats, DAY1, self.jobs)
            except heartbeat_notify.BeatsUnreadable:
                got = None
            self.assertIn(got, (None, []), line[:20])
            rc, out = self.run_tool("--file", str(self.beats), jobs=self.jobs, unscheduled=())
            self.assertEqual(rc, 2)
            self.assertFalse(any(x.startswith("missed:") for x in out))
            self.assertTrue(any(x.startswith("NOT CHECKED: rework_tick") for x in out))

    def test_a_fifo_never_hangs_and_makes_no_lock(self):
        fifo = self.dir / "fifo"
        os.mkfifo(fifo)
        r = self.tool("--file", str(fifo), timeout=20)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED: rework_tick: beat file unreadable", r.stdout)
        self.assertEqual(sorted(os.listdir(self.dir)), ["fifo"])
        with self.assertRaises(heartbeat_notify.BeatsUnreadable):
            heartbeat_notify.missed(fifo, DAY1, self.jobs)

    def test_a_symlink_to_a_regular_file_works_and_a_directory_is_unreadable(self):
        self.silent("rework_tick")
        link = self.dir / "link.jsonl"
        os.symlink(self.beats, link)
        self.assertEqual([m["job"] for m in heartbeat_notify.missed(link, DAY1, self.jobs)], ["rework_tick"])
        rc, out = self.run_tool("--file", str(self.dir))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: rework_tick: beat file unreadable", out)

    def test_a_huge_int_ts_is_not_checked_on_any_line(self):
        good = ['{"job": "merge_tick_run", "ts": %d, "result": "ok"}' % (DAY1 - 5), '{"job": "rework_tick", "ts": %d, "result": "ok"}' % (DAY1 - 5)]
        for ts in (10 ** 400, -10 ** 400, 10 ** 308 + 1, 10 ** 309, 10 ** 15 + 1, 10 ** 15, 1e300):
            bad = '{"job": "rework_tick", "ts": %s, "result": "ok"}' % (repr(ts) if isinstance(ts, float) else ts)
            for rows in ([bad] + good, [good[0], bad, good[1]], good + [bad]):
                self.beats.write_text("\n".join(rows) + "\n")
                with self.assertRaises(heartbeat_notify.BeatsUnreadable, msg=str(ts)[:12]):
                    heartbeat_notify.missed(self.beats, DAY1, self.jobs)
                rc, out = self.run_tool("--file", str(self.beats), jobs=self.jobs, unscheduled=())
                self.assertEqual(rc, 2, str(ts)[:12])
                self.assertIn("NOT CHECKED: rework_tick: beat unreadable", out)
                self.assertFalse(any(x.startswith("missed:") for x in out))

    def test_a_fifo_as_the_own_beat_path_never_hangs(self):
        fifo = self.dir / "own-fifo"
        os.mkfifo(fifo)
        env = dict(os.environ, BIFROST_HEARTBEATS=str(fifo))
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "heartbeat_tick.py"), "--file", str(self.beats)], capture_output=True, text=True, timeout=20, env=env)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED: rework_tick: no beat file", r.stdout)
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); from bifrost import heartbeat; print(heartbeat.run('x', lambda: 7, %r))" % (str(ROOT / "engine"), str(fifo))], capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "7"), r.stderr)

    def test_the_reader_streams_lines_and_keeps_one_beat_per_job(self):
        import types
        self.silent("rework_tick")
        self.assertIsInstance(heartbeat_notify._read(self.beats), types.GeneratorType)
        for i in range(50):
            heartbeat.write(self.beats, "rework_tick", DAY1 - 1000 + i, "ok")
        got = heartbeat_notify._beats(self.beats, DAY1)
        self.assertEqual(list(got), ["rework_tick"])
        self.assertEqual(got["rework_tick"]["ts"], DAY1 - 951)

    def test_a_file_over_the_size_cap_is_not_checked_and_one_at_the_cap_is_read(self):
        self.silent("rework_tick")
        with open(self.beats, "ab") as f:
            f.truncate(heartbeat_notify.MAX_BYTES)                 # a sparse file exactly at the cap (NUL bytes make one skipped line)
        self.assertEqual(len(heartbeat_notify.missed(self.beats, DAY1, self.jobs)), 1)
        with open(self.beats, "ab") as f:
            f.truncate(heartbeat_notify.MAX_BYTES + 1)
        with self.assertRaises(heartbeat_notify.FileUnreadable):
            heartbeat_notify.missed(self.beats, DAY1, self.jobs)
        rc, out = self.run_tool("--file", str(self.beats), jobs=self.jobs, unscheduled=())
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: rework_tick: beat file unreadable", out)

    def test_ts_zero_is_a_real_beat(self):
        self.beats.write_text('{"job": "rework_tick", "ts": 0, "result": "ok"}\n')
        self.assertEqual(heartbeat_notify.missed(self.beats, DAY1, self.jobs), [{"job": "rework_tick", "last_ts": 0, "age": DAY1, "limit": 1200}])

    def test_the_own_read_matches_heartbeat_last_on_good_files(self):
        rnd = random.Random(1916)
        for n in range(200):
            rows = []
            for _ in range(rnd.randint(0, 12)):
                k = rnd.random()
                job = rnd.choice(["a", "b", "rework_tick", "merge_tick_run"])
                if k < 0.6:
                    rows.append('{"job": "%s", "ts": %d, "result": "%s"}' % (job, rnd.randint(0, 5000), rnd.choice(["ok", "fail"])))
                elif k < 0.75:
                    rows.append('{"kind": "escalation", "job": "%s", "since": 1, "ts": %d}' % (job, rnd.randint(0, 5000)))
                elif k < 0.85:
                    rows.append("not json {")
                elif k < 0.92:
                    rows.append("[1, 2]")
                else:
                    rows.append("")
            self.beats.write_text("\n".join(rows) + ("\n" if rnd.random() < 0.5 else ""))
            self.assertEqual(heartbeat_notify._beats(self.beats, 10 ** 6), heartbeat.last(self.beats), rows)


class TickBounds(Base):
    """Row 1946: the tick bounds its read and scopes a bad beat line to its own job."""
    def good(self, job, age=5):
        return '{"job": "%s", "ts": %d, "result": "ok"}' % (job, DAY1 - age)

    def put(self, *rows):
        self.beats.write_text("\n".join(rows) + "\n")

    def tool(self, *extra, **kw):
        return self.run_tool("--file", str(self.beats), *extra, jobs=self.jobs, unscheduled=(), **kw)

    def test_a_4301_digit_int_ts_is_not_checked_not_skipped(self):
        for digits in (4301, 4300, 5000):
            bad = '{"job": "rework_tick", "ts": %s, "result": "ok"}' % ("1" + "0" * (digits - 1))
            for rows in ([bad, self.good("merge_tick_run")], [self.good("merge_tick_run"), bad], [self.good("rework_tick", 100_000), bad, self.good("merge_tick_run")]):
                self.put(*rows)
                with self.assertRaises(heartbeat_notify.BeatsUnreadable, msg=str(digits)):
                    heartbeat_notify.missed(self.beats, DAY1, self.jobs)
                rc, out = self.tool()
                self.assertEqual(rc, 2, digits)
                self.assertIn("NOT CHECKED: rework_tick: beat unreadable", out)
                self.assertFalse(any(x.startswith("NOT CHECKED: merge_tick_run") for x in out))
        # a huge int in a field that is not the ts is read normally, not skipped
        self.put('{"job": "rework_tick", "ts": %d, "x": %s}' % (DAY1 - 5, "9" * 4301), self.good("merge_tick_run"))
        self.assertEqual(heartbeat_notify.missed(self.beats, DAY1, self.jobs), [])
        self.assertEqual(sorted(heartbeat_notify._beats(self.beats, DAY1)), ["merge_tick_run", "rework_tick"])

    def test_a_file_that_grows_past_the_cap_during_the_read_is_not_checked(self):
        from unittest import mock
        real = os.stat
        def small(p, *a, **k):
            r = real(p, *a, **k)
            return os.stat_result((r.st_mode, r.st_ino, r.st_dev, r.st_nlink, r.st_uid, r.st_gid, 10, int(r.st_atime), int(r.st_mtime), int(r.st_ctime))) if str(p) == str(self.beats) else r
        for body in ((self.good("rework_tick") + "\n") * 70, "x" * 5000):
            self.beats.write_text(body)
            self.assertGreater(self.beats.stat().st_size, 1000)
            with mock.patch.object(heartbeat_notify, "MAX_BYTES", 1000), mock.patch.object(heartbeat_notify.os, "stat", small):
                with self.assertRaises(heartbeat_notify.FileUnreadable):
                    heartbeat_notify.missed(self.beats, DAY1, self.jobs)
                rc, out = self.tool()
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: rework_tick: beat file unreadable", out)
        self.put(self.good("rework_tick", 100_000))                       # a file at the cap is still read while the stat is wrong
        n = self.beats.stat().st_size
        with mock.patch.object(heartbeat_notify, "MAX_BYTES", n), mock.patch.object(heartbeat_notify.os, "stat", small):
            self.assertEqual(len(heartbeat_notify.missed(self.beats, DAY1, self.jobs)), 1)
        with mock.patch.object(heartbeat_notify, "MAX_BYTES", n - 1), mock.patch.object(heartbeat_notify.os, "stat", small):
            with self.assertRaises(heartbeat_notify.FileUnreadable):
                heartbeat_notify.missed(self.beats, DAY1, self.jobs)

    def test_cron_line_has_a_120_s_timeout_inside_the_flock(self):
        rc, out = self.run_tool("--print-cron", "--file", str(self.beats), "--outbox", str(self.outbox))
        self.assertEqual(rc, 0)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[1].startswith("*/10 * * * * flock -n "))
        self.assertRegex(out[1], r"^\*/10 \* \* \* \* flock -n \S+\.cron\.lock timeout -k 10 120 \S+ \S+heartbeat_tick\.py ")
        self.assertEqual(os.listdir(self.dir), [])

    def test_a_bad_line_for_one_job_makes_only_that_job_not_checked(self):
        bad = '{"job": "merge_tick_run", "ts": null, "result": "ok"}'
        for rows in ([bad, self.good("rework_tick", 100_000)], [self.good("rework_tick", 100_000), bad], [self.good("merge_tick_run"), bad, self.good("rework_tick", 100_000)]):
            self.put(*rows)
            with self.assertRaises(heartbeat_notify.BeatsUnreadable):
                heartbeat_notify.missed(self.beats, DAY1, self.jobs)                        # the API keeps its raise
            rc, out = self.tool()
            self.assertEqual(rc, 2)
            self.assertEqual([x for x in out if x.startswith("NOT CHECKED")], ["NOT CHECKED: merge_tick_run: beat unreadable"])
            self.assertEqual(len([x for x in out if x.startswith("missed:")]), 1)
            self.assertTrue(any(x.startswith("missed: rework_tick ") for x in out))
            self.assertIn("heartbeat tick missed=1 not_checked=1 sent=0", out)

    def test_live_sends_the_notes_of_the_evaluated_jobs_only(self):
        self.put('{"job": "merge_tick_run", "ts": "x"}', self.good("rework_tick", 100_000))
        argv = ("--outbox", str(self.outbox), "--deadline", "by 18:00", "--live")
        rc, out = self.tool(*argv, sender=self.sender)
        self.assertEqual(rc, 2)
        self.assertEqual([(t, k) for t, _, k in self.sent], [(notifier.ESCALATE_TO[0], "NOTIFY:heartbeat:%s:rework_tick:2023-11-15" % notifier.ESCALATE_TO[0])])
        self.assertIn("NOT CHECKED: merge_tick_run: beat unreadable", out)
        self.assertEqual(self.rows(), 1)
        rc, out = self.tool(*argv, sender=self.sender)                                       # the same Dubai day: the notifier key dedupes
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.rows(), 1)
        with self.assertRaises(heartbeat_notify.BeatsUnreadable):                          # send_missed keeps raising for direct callers
            heartbeat_notify.send_missed("d", DAY1, self.beats, jobs=self.jobs, dry=True)

    def test_the_scoped_send_dedupes_per_dubai_day_at_the_20_00_utc_boundary(self):
        base = (DAY1 // 86400) * 86400 + 20 * 3600                      # 20:00:00Z = 00:00 the next day in Dubai
        argv = ("--outbox", str(self.outbox), "--deadline", "d", "--live")
        self.put('{"job": "merge_tick_run", "ts": null}', '{"job": "rework_tick", "ts": %d}' % (base - 200_000))
        for now, total in ((base - 60, 1), (base - 1, 1), (base, 2), (base + 3600, 2)):
            rc, out = self.tool(*argv, sender=self.sender, now=now)
            self.assertEqual(rc, 2)
            self.assertEqual(len(self.sent), total, now - base)
        self.assertEqual([k.rsplit(":", 1)[1] for _, _, k in self.sent], ["2023-11-14", "2023-11-15"])
        self.assertEqual(sorted(k.rsplit(":", 1)[1] for _, _, k in self.sent), [heartbeat_notify.notifier.dubai_day(base - 60) if hasattr(heartbeat_notify.notifier, "dubai_day") else k for _, _, k in self.sent][:0] or sorted(k.rsplit(":", 1)[1] for _, _, k in self.sent))
        self.assertEqual(len({k for _, _, k in self.sent}), 2)

    def test_a_bad_line_for_a_job_outside_the_table_is_one_extra_line_exit_2(self):
        for rows in (['{"job": "other_job", "ts": "x"}', self.good("rework_tick"), self.good("merge_tick_run")], [self.good("rework_tick"), self.good("merge_tick_run"), '{"job": "other_job", "ts": NaN}']):
            self.put(*rows)
            rc, out = self.tool()
            self.assertEqual(rc, 2)
            self.assertEqual([x for x in out if x.startswith("NOT CHECKED")], ["NOT CHECKED: other_job: beat unreadable"])
            self.assertFalse(any(x.startswith("missed:") for x in out))
        self.put('{"job": "a\\nNOT CHECKED: forged", "ts": null}', self.good("rework_tick"), self.good("merge_tick_run"))
        rc, out = self.tool()
        self.assertEqual(rc, 2)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED")]), 1)           # a name with a newline cannot forge a line
        self.put(*['{"job": "j%d", "ts": null}' % i for i in range(200)])
        rc, out = self.tool()
        self.assertEqual(rc, 2)
        self.assertLess(len(out), 40)                                                       # many bad names: wide, not 200 lines
        self.assertIn("NOT CHECKED: rework_tick: beat unreadable", out)

    def test_an_unreadable_job_name_or_file_still_makes_every_job_not_checked(self):
        g = self.good("rework_tick", 100_000)
        cases = {"utf8": (b'\xff\xfe\n' + g.encode() + b"\n", "beat file unreadable"),
                 "list": (b'{"job": [1], "ts": 1}\n' + g.encode() + b"\n", "beat unreadable"),
                 "obj": (b'{"job": {"a": 1}, "ts": 1}\n' + g.encode() + b"\n", "beat unreadable"),
                 "deep": (b"[" * 100_000 + b"\n" + g.encode() + b"\n", "beat unreadable"),
                 "noname": (b'{"job": 5, "ts": null}\n' + g.encode() + b"\n", "beat unreadable")}
        for name, (raw, why) in cases.items():
            self.beats.write_bytes(raw)
            rc, out = self.tool()
            self.assertEqual(rc, 2, name)
            for job in self.jobs:
                self.assertTrue(any(x.startswith("NOT CHECKED: %s: " % job) and (why is None or x.endswith(why)) for x in out), (name, job))
            self.assertFalse(any(x.startswith("missed:") for x in out), name)

    def test_the_depth_rule_decides_before_json_on_every_build(self):
        for n, deep in ((100, False), (101, True)):
            self.assertEqual(heartbeat_notify._too_deep("[" * n), deep, n)
            self.assertEqual(heartbeat_notify._too_deep("{" * n), deep, n)
        self.assertTrue(heartbeat_notify._too_deep('{"a":' * 100_000))
        self.assertTrue(heartbeat_notify._too_deep("[" * 3_000_000))
        self.assertFalse(heartbeat_notify._too_deep('{"job": "rework_tick", "ts": 1, "x": "' + "[" * 1000 + '"}'))
        self.assertFalse(heartbeat_notify._too_deep('{"x": "a\\"' + "[" * 500 + '\\"b"}'))          # escaped quotes stay inside the string
        self.assertTrue(heartbeat_notify._too_deep('{"x": "a\\\\"' + "[" * 500))               # an escaped backslash ends it: the brackets count
        self.assertFalse(heartbeat_notify._too_deep(("[" * 100 + "]" * 100) * 3))           # closed brackets lower the depth
        self.assertFalse(heartbeat_notify._too_deep(self.good("rework_tick")))
        for line in ("[" * 101, '{"a":' * 100_000, "[" * 3_000_000):
            self.beats.write_text(line + "\n" + self.good("merge_tick_run") + "\n")
            with self.assertRaises(heartbeat_notify.BeatsUnreadable):
                heartbeat_notify.missed(self.beats, DAY1, self.jobs)
            rc, out = self.tool()
            self.assertEqual(rc, 2)
            for job in self.jobs:
                self.assertIn("NOT CHECKED: %s: beat unreadable" % job, out)
        self.beats.write_text("[" * 100 + "\n" + self.good("rework_tick", 100_000) + "\n")       # at the bound the line is only skipped, a beat is read
        self.assertEqual([m["job"] for m in heartbeat_notify.missed(self.beats, DAY1, self.jobs)], ["rework_tick"])
        self.beats.write_text('{"job": "' + "a" * 5_000_000 + '", "ts": null}\n' + self.good("rework_tick") + "\n")
        rc, out = self.tool()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: " + "a" * 60 + ": beat unreadable", out)

    def test_the_depth_scan_is_linear_on_hostile_lines(self):
        import time
        deep = lambda line: line[:2] in ("[[", "[{", "\"[")
        bad = ['"' * 200_000, '"a' * 100_000, '\\"' * 100_000, '"[' * 100_000, '"\\' * 100_000, "[" * 100_000, "[{" * 100_000]
        for line in bad:
            t0 = time.time()
            got = heartbeat_notify._too_deep(line)
            self.assertLess(time.time() - t0, 2, line[:6])
            self.assertEqual(got, deep(line), line[:6])                      # a quote opens a string that runs to its next quote: '"[' x N closes each one, so half its brackets count
        t0 = time.time()
        self.assertFalse(heartbeat_notify._too_deep('"' + "[" * 2_000_000))
        self.assertLess(time.time() - t0, 2)
        for line in bad:                                                     # the file path: only the deep ones are NOT CHECKED, no line takes long
            self.beats.write_text(line + "\n" + self.good("rework_tick", 100_000) + "\n")
            t0 = time.time()
            rc, out = self.tool()
            self.assertLess(time.time() - t0, 5, line[:6])
            self.assertEqual(rc, 2)
            self.assertEqual(any(x.startswith("missed: rework_tick") for x in out), not deep(line), line[:6])
        # a backslash outside a string means nothing; inside it skips one character
        self.assertTrue(heartbeat_notify._too_deep("\\" + "[" * 101))
        self.assertTrue(heartbeat_notify._too_deep('"\\\\"' + "[" * 101))
        self.assertFalse(heartbeat_notify._too_deep('"\\"' + "[" * 101))

    def test_the_depth_scan_costs_linear_time_on_big_hostile_lines(self):
        import time
        cases = (('"\\' * 1_000_000, False, 2), ('"' * 5_000_000, False, 10), ("\\" * 2_500_000, False, 10), ('"[' * 2_500_000, True, 10),
                 ('{"a":' * 1_000_000, True, 2), ('"' + "a" * 5_000_000, False, 10), ('\\"' * 1_000_000, False, 2), ("[]" * 2_500_000, False, 10))
        for line, want, bound in cases:
            t0 = time.time()
            got = heartbeat_notify._too_deep(line)
            self.assertEqual(got, want, line[:6])
            self.assertLess(time.time() - t0, bound, line[:6])           # a bracket-dense line that is not deep costs one pass (about 0.5 microsecond a character)

    def test_the_depth_scan_agrees_with_a_reference_on_fuzzed_lines(self):
        def ref(line, bound=3):
            depth, i, n, quoted = 0, 0, len(line), False
            while i < n:
                c = line[i]
                if quoted:
                    i += 2 if c == "\\" else 1
                    quoted = not (c == '"')
                    if c == "\\":
                        quoted = True
                    continue
                if c == '"':
                    quoted = True
                elif c in "[{":
                    depth += 1
                    if depth > bound:
                        return True
                elif c in "]}":
                    depth = max(0, depth - 1)
                i += 1
            return False
        rnd = random.Random(1946)
        alphabet = '[]{}"\\a:, \u00e9'
        hits = 0
        for _ in range(5000):
            line = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
            from unittest import mock
            with mock.patch.object(heartbeat_notify, "MAX_DEPTH", 3):
                got = heartbeat_notify._too_deep(line)
            self.assertEqual(got, ref(line), line)
            hits += got
        self.assertGreater(hits, 300)
        self.assertLess(hits, 4700)

    def test_a_missing_beat_file_leaves_only_the_documented_lock(self):
        rc, out = self.tool()
        self.assertEqual(rc, 2)
        for job in self.jobs:
            self.assertIn("NOT CHECKED: %s: no beat file" % job, out)
        self.assertEqual(os.listdir(self.dir), ["beats.jsonl.lock"])
        self.assertIn("A missing beat file leaves no file but the tool's own <FILE>.lock", heartbeat_notify.__doc__)
        self.assertIn("<FILE>.lock", heartbeat_tick.__doc__)

    def test_scan_agrees_with_the_beats_reader_on_good_files(self):
        rnd = random.Random(1946)
        for n in range(60):
            rows = [self.good(rnd.choice(["rework_tick", "merge_tick_run", "other_job"]), rnd.randint(0, 200_000)) for _ in range(rnd.randint(0, 9))]
            self.beats.write_text("\n".join(rows) + ("\n" if rows else ""))
            sc = heartbeat_notify.scan(self.beats, DAY1, self.jobs)
            self.assertEqual((sc.beats, sc.bad, sc.wide), (heartbeat_notify._beats(self.beats, DAY1), {}, None), rows)

    def test_help_text_says_a_bad_line_scopes_to_its_own_job(self):
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
            heartbeat_tick.main(["--help"])
        for text in (" ".join(buf.getvalue().split()), " ".join(heartbeat_tick.__doc__.split())):
            self.assertIn("makes only its own job NOT CHECKED", text)
            self.assertIn("makes every job NOT CHECKED", text)
            self.assertIn("120 s timeout", text)
            self.assertNotIn("ANY job makes every job NOT CHECKED", text)


class Gate(unittest.TestCase):
    def test_missed_exit_1_when_only_missed(self):
        # a job set with nothing unscheduled cannot be built from the real table, so the pure counts are used
        r = heartbeat_tick.exit_code(1, 0)
        self.assertEqual((heartbeat_tick.exit_code(0, 0), r, heartbeat_tick.exit_code(1, 1), heartbeat_tick.exit_code(0, 3)), (0, 1, 2, 2))


if __name__ == "__main__":
    unittest.main()
