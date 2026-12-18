"""Row 1923: tools/merge_failed_run.py, one scheduled run: poll the code repo on its own state file, keep only MERGE_FAILED events, run tools/merge_failed_tick.py (dry unless the apply file exists). The poll and the tick are handed in; no process, KV, network, crontab or clock is real."""
import datetime
import fcntl
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests.test_g11_merge_failed_tick import HEAD, NOW, ev, kvl, row4  # noqa: E402
import merge_failed_tick as mft  # noqa: E402

REPO = "insyncalan/bifrost-2.0"
STAMP = datetime.datetime(2026, 12, 2, 10, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))


def tool():
    import merge_failed_run
    return merge_failed_run


class FakePoll:
    def __init__(self, events=(), rc=0, status="ok"):
        self.calls, self.events, self.rc, self.status = [], list(events), rc, status
    def __call__(self, argv, out=print):
        self.calls.append(list(argv))
        for e in self.events:
            out(json.dumps(e, sort_keys=True))
        out("poll %s new=%d mapped=%d skipped=0" % (self.status, len(self.events), len(self.events)))
        return self.rc


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.lines, self.ticks = [], []
    def p(self, name):
        return os.path.join(self.state, name)
    def go(self, poll, k=None, extra=()):
        def tick(argv, out=print):
            self.ticks.append(list(argv))
            return mft.main(argv, opener=lambda name: k, out=out, clock=lambda: NOW, sender=lambda to, text, key: True)      # row 2389: the run also sends fix orders; this file hands in a sender that sends nothing
        return tool().main(["--repo", REPO, "--state-dir", self.state, *extra], poll=poll, tick=tick, out=self.lines.append, now=STAMP)
    def last(self):
        return self.lines[-1]


class Runner(Base):
    def test_own_poll_state_file(self):
        poll = FakePoll()
        self.assertEqual(self.go(poll, kvl({"1": row4()})), 0)
        argv = poll.calls[0]
        self.assertEqual((argv[argv.index("--state-file") + 1], argv[argv.index("--repo") + 1]), (self.p("merge-failed-poll.json"), REPO))
    def test_default_is_dry_and_writes_nothing(self):
        k = kvl({"1": row4()})
        self.assertEqual(self.go(FakePoll([ev("1")]), k), 0, self.lines)
        self.assertNotIn("--apply", self.ticks[0])
        self.assertTrue(any(x.startswith("merge failed tick moves=1 applied=0 ") and x.endswith("dry-run") for x in self.lines), self.lines)
        self.assertIn("would move 1 4 -> 4R (job to dev-a, head %s)" % HEAD[:8], self.lines)
        self.assertEqual((k.guard.calls, k.bucket.updates), ([], []))
        self.assertTrue(self.last().endswith("mode=dry exit=0"), self.last())
    def test_held_lock_starts_nothing(self):
        poll = FakePoll([ev("1")])
        held = open(self.p("merge-failed.lock"), "a")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.go(poll, kvl({"1": row4()})), 0)
        self.assertEqual((poll.calls, self.ticks), ([], []))
        self.assertEqual(len(self.lines), 1)
        self.assertIn("busy", self.lines[0])
    def test_kv_down_is_not_checked(self):
        self.assertEqual(self.go(FakePoll([ev("1")]), None), 2)
        self.assertTrue(self.last().endswith("exit=2 not run clean"), self.last())
    def test_poll_failure_is_not_clean(self):
        self.assertEqual(self.go(FakePoll(rc=2, status="not_checked"), kvl({"1": row4()})), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: repo %s: poll" % REPO) for x in self.lines), self.lines)
        self.assertIn("not run clean", self.last())
    def test_bad_arguments_refused_before_anything(self):
        poll = FakePoll()
        self.assertEqual((tool().main(["--repo", REPO, "--state-dir", self.p("nope")], poll=poll, tick=None, out=self.lines.append, now=STAMP), poll.calls), (1, []))
        self.assertTrue(self.lines[0].startswith("REFUSED"))

class Events(Base):
    def read(self):
        with open(self.p("merge-failed-events.json")) as f:
            return json.load(f)
    def test_only_merge_failed_kept(self):
        other = [{"name": "MERGED", "source": "github", "event_id": "m1"}, {"name": "CI_RESULT", "source": "github", "event_id": "c1"}]
        e = ev("1")
        self.assertEqual(self.go(FakePoll(other + [e]), kvl({"1": row4()})), 0)
        self.assertEqual(self.read(), [e])
    def test_same_event_twice_is_kept_once(self):
        e = ev("1")
        self.go(FakePoll([e, e]), kvl({"1": row4()}))
        self.go(FakePoll([e]), kvl({"1": row4()}))
        self.assertEqual(self.read(), [e])
    def test_newest_500_kept(self):
        evs = [dict(ev("1"), event_id="e%d" % i) for i in range(520)]
        self.go(FakePoll(evs), kvl({"1": row4()}))
        got = self.read()
        self.assertEqual((len(got), got[0]["event_id"], got[-1]["event_id"]), (500, "e20", "e519"))
    def test_bad_events_file_is_not_overwritten(self):
        for bad in ('{"a": 1}', "not json"):
            open(self.p("merge-failed-events.json"), "w").write(bad)
            poll = FakePoll([ev("1")])
            self.lines.clear()
            self.assertEqual(self.go(poll, kvl({"1": row4()})), 2)
            self.assertEqual((open(self.p("merge-failed-events.json")).read(), poll.calls, self.ticks), (bad, [], []))
            self.assertTrue(any(x.startswith("NOT CHECKED: events file") for x in self.lines), self.lines)


class Guards(Base):
    def test_tick_crash_is_not_checked(self):
        self.assertEqual(tool().main(["--repo", REPO, "--state-dir", self.state], poll=FakePoll(), tick=lambda argv, out=print: 1 // 0, out=self.lines.append, now=STAMP), 2)
        self.assertIn("NOT CHECKED: tick crashed (ZeroDivisionError)", self.lines)
        self.assertIn("not run clean", self.last())
    def refused(self, make):
        make(self.p("merge-failed-events.json"))
        poll = FakePoll([ev("1")])
        self.assertEqual(self.go(poll, kvl({"1": row4()})), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: events file") for x in self.lines), self.lines)
        self.assertEqual((poll.calls, self.ticks, sorted(os.listdir(self.state))), ([], [], ["merge-failed-events.json", "merge-failed.lock"]))
    def test_nested_json_events_file(self):
        self.refused(lambda path: open(path, "w").write("[" * 200000))
    def test_events_file_is_a_directory(self):
        self.refused(os.mkdir)
    def test_events_file_is_a_fifo(self):
        self.refused(os.mkfifo)
    def test_events_file_is_a_symlink(self):
        real, link = self.p("real.json"), self.p("merge-failed-events.json")
        open(real, "w").write("[]")
        os.symlink(real, link)
        poll = FakePoll([ev("1")])
        self.assertEqual(self.go(poll, kvl({"1": row4()})), 2)
        self.assertEqual((poll.calls, self.ticks, os.readlink(link), open(real).read(), self.lines[0][:24]), ([], [], real, "[]", "NOT CHECKED: events file"))
    def lock_refused(self, make):
        fifo = self.p("merge-failed.lock")
        make(fifo)
        poll, res = FakePoll([ev("1")]), []
        t = threading.Thread(target=lambda: res.append(self.go(poll, kvl({"1": row4()}))), daemon=True)
        t.start()
        t.join(5)
        if t.is_alive():
            os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
            self.fail("open of the lock hangs")
        self.assertEqual((res, poll.calls, self.ticks), ([2], [], []))
        self.assertTrue(self.lines[0].startswith("NOT CHECKED: lock cannot be opened"), self.lines)
    def test_write_error_is_not_checked(self):
        poll = FakePoll([ev("1")])
        with mock.patch("os.replace", side_effect=OSError(28, "No space left")):
            self.assertEqual(self.go(poll, kvl({"1": row4()})), 2)
        self.assertIn("NOT CHECKED: events file cannot be written (OSError)", self.lines)
        self.assertTrue(self.last().endswith("exit=2 not run clean") and not self.ticks, self.lines)
    def test_unwritable_state_dir_with_lock_present(self):
        if os.geteuid() == 0:
            return
        open(self.p("merge-failed.lock"), "w").close()
        os.chmod(self.state, 0o500)
        self.addCleanup(os.chmod, self.state, 0o700)
        self.assertEqual(self.go(FakePoll([ev("1")]), kvl({"1": row4()})), 2)
        self.assertIn("NOT CHECKED: events file cannot be written (PermissionError)", self.lines)
        self.assertTrue(self.last().endswith("exit=2 not run clean"), self.lines)
    def test_lock_is_a_fifo(self):
        self.lock_refused(os.mkfifo)
    def test_lock_cannot_be_opened(self):
        self.lock_refused(os.mkdir)


class TicketLess(Base):
    def test_ticketless_event_is_not_checked(self):
        k = kvl({"1": row4()})
        self.assertEqual(self.go(FakePoll([ev(None)]), k), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: MERGE_FAILED has no ticket") for x in self.lines), self.lines)
        self.assertTrue(self.last().endswith("exit=2 not run clean"), self.last())
        self.assertEqual((k.guard.calls, k.bucket.updates), ([], []))


class Apply(Base):
    def test_apply_file_adds_apply(self):
        open(self.p("merge-failed.apply"), "w").close()
        k = kvl({"1": row4()})
        self.assertEqual(self.go(FakePoll([ev("1")]), k), 0, self.lines)
        self.assertTrue("--apply" in self.ticks[0] and "mode=apply" in self.last() and k.bucket.updates == ["1"])
        os.remove(self.p("merge-failed.apply"))      # file removed: dry again
        self.ticks.clear()
        self.go(FakePoll(), kvl({"1": row4()}))
        self.assertTrue("--apply" not in self.ticks[0] and "mode=dry" in self.last())


class Cron(unittest.TestCase):
    def test_print_cron_line(self):
        lines = []
        self.assertEqual(tool().main(["--print-cron", "--state-dir", "/s", "--repo-dir", "/r", "--repo", REPO], out=lines.append), 0)
        self.assertTrue(len(lines) == 2 and lines[0].startswith("#") and "mkdir -p /s/logs" in lines[0], lines)
        c = lines[1]
        self.assertTrue(c.startswith("*/10 * * * * flock -n /s/merge-failed.cron.lock timeout -k 10 600 python3 /r/tools/merge_failed_run.py "), c)
        self.assertTrue(c.endswith(">> /s/logs/merge-failed-tick.out 2>&1") and "--apply" not in c, c)


if __name__ == "__main__":
    unittest.main()
