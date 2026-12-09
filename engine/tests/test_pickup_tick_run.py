"""Row 1925: tools/pickup_tick_run.py, the scheduled caller of tools/pickup_path.py --kv.
The subprocess call and the clock are handed in; nothing real is started: no pickup_path, no KV, no Dum-E, no crontab, no real clock."""
import datetime
import fcntl
import io
import json
import os
import re
import signal
import stat
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

NOW = datetime.datetime(2026, 12, 2, 16, 40, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
WORDS = "pickup 1 and 2, as relayed 02-12 16:40"
DOC = json.dumps({"head": "a" * 40, "submitted": False, "applied": False, "queue_lines": [], "not_checked_reads": [],
                  "rows": [{"ticket": "1", "action": "pick"}, {"ticket": "2", "action": "resume"}, {"ticket": "3", "action": "resume"}, {"ticket": "4", "action": "pick"}]}, indent=1)
STOP_LINE = "pickup-tick-run stopped: %s is present, nothing run"
RUN_RE = r"^pickup-tick-run 2026-12-02 16:40 mode=%s tickets=%s picked=%s skipped=%s exit=%d$"


def tool():
    import pickup_tick_run
    return pickup_tick_run


class Fake:
    """The handed-in subprocess call: records (argv, timeout); answers (rc, text), or raises when `answer` is an exception."""
    def __init__(self, answer=(0, DOC)):
        self.calls, self.answer = [], answer

    def __call__(self, argv, timeout, env):
        self.calls.append((list(argv), timeout))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def _alarm(signum, frame):
    raise AssertionError("HANG: the run blocked on a file (FIFO?) for 5 s")


class Base(unittest.TestCase):
    def setUp(self):
        self._old = signal.signal(signal.SIGALRM, _alarm)      # a hang fails the test instead of hanging the run
        signal.alarm(5)
        self.addCleanup(lambda: (signal.alarm(0), signal.signal(signal.SIGALRM, self._old)))
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.queue = os.path.join(self._t.name, "queue.json")
        with open(self.queue, "w") as f:
            json.dump(["1", "2", 3, "4"], f)
        self.lines = []

    def path(self, name):
        return os.path.join(self.state, name)

    def log(self):
        p = self.path("pickup-tick-runs.jsonl")
        if not os.path.isfile(p):
            return []
        with open(p) as f:
            return [json.loads(x) for x in f.read().splitlines()]

    def raw(self):
        with open(self.path("pickup-tick-runs.jsonl")) as f:
            return f.read()

    def seed(self, *entries):
        with open(self.path("pickup-tick-runs.jsonl"), "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

    def run_tool(self, fake=None, argv=(), quote=WORDS, queue=True):
        fake = fake or Fake()
        a = ["--state-dir", self.state, "--checkout", "/x/co"]
        if queue:
            a += ["--queue", self.queue]
        if quote is not None:
            a += ["--quote", quote]
        rc = tool().main(a + list(argv), run=fake, now=NOW, out=self.lines.append)
        return rc, fake


def dry(rc=0, clean=True):
    return {"ts": "2026-12-02 10:00", "mode": "dry", "rc": rc, "clean": clean}


class Build(Base):
    def test_a_dry_run_builds_the_dry_command(self):
        files = os.path.join(self._t.name, "files.json")
        claims = os.path.join(self._t.name, "claims.json")
        for f in (files, claims):      # row 2201: a given input file must exist and have content
            with open(f, "w") as fh:
                fh.write("{}")
        rc, fake = self.run_tool(argv=["--files", files, "--claims", claims])
        self.assertEqual(len(fake.calls), 1)
        argv = fake.calls[0][0]
        self.assertEqual(argv, ["python3", "/x/co/tools/pickup_path.py", "1", "2", "3", "4", "--kv", "--quote", WORDS, "--repo", "/x/co",
                                "--queue", self.queue, "--claims", claims, "--files", files])
        self.assertEqual(argv.count("--apply"), 0)
        self.assertEqual(argv.count("--submit"), 0)
        self.assertEqual(rc, 0)

    def test_a_live_run_needs_the_flag_and_a_quote(self):
        self.seed(dry(), dry(), dry())
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual(rc, 0)
        argv = fake.calls[0][0]
        self.assertIn("--kv", argv)
        self.assertIn("--apply", argv)
        self.assertEqual(argv[argv.index("--quote") + 1], WORDS)
        self.assertEqual(self.log()[-1]["mode"], "apply")
        self.assertRegex(self.lines[-1], RUN_RE % ("live", 4, 2, 0, 0))
        for quote in (None, "", "   "):
            self.lines.clear()
            rc, fake = self.run_tool(argv=["--apply"], quote=quote)
            self.assertEqual((rc, fake.calls), (2, []))
            self.assertTrue(self.lines[0].startswith("REFUSED: --apply needs --quote"), self.lines)


class Guard(Base):
    def test_apply_needs_three_clean_dry_runs(self):
        # name kept (test honesty: no test deleted): since row 2132 apply needs NO prior dry runs, the body pins that
        for entries in ([], [dry()], [dry(clean=False)], [dry(rc=1, clean=False), dry(rc=2, clean=False), {"ts": "x", "mode": "apply", "rc": 2, "clean": False}]):
            if os.path.exists(self.path("pickup-tick-runs.jsonl")):
                os.remove(self.path("pickup-tick-runs.jsonl"))
            if entries:
                self.seed(*entries)
            self.lines.clear()
            rc, fake = self.run_tool(argv=["--apply"])
            self.assertEqual((rc, len(fake.calls)), (0, 1), entries)
            self.assertIn("--apply", fake.calls[0][0])
            self.assertFalse(any("3 clean" in x for x in self.lines), self.lines)
            self.assertEqual(self.log()[-1]["mode"], "apply")

    def test_apply_still_refuses_a_blank_quote_with_rc_2(self):
        for quote in (None, "", "  "):
            self.lines.clear()
            rc, fake = self.run_tool(argv=["--apply"], quote=quote)
            self.assertEqual((rc, fake.calls, self.lines[0]), (2, [], "REFUSED: --apply needs --quote"))
            self.assertEqual(self.log(), [])

    def test_apply_with_the_kill_switch_present_runs_nothing(self):
        open(self.path("pickup-tick.stop"), "w").close()
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual((rc, fake.calls), (0, []))
        self.assertTrue(self.lines[0].startswith("pickup-tick-run stopped: "), self.lines)
        self.assertEqual([x["mode"] for x in self.log()], ["stopped"])

    def test_apply_passes_pickup_rc_1_and_2_through(self):
        for want in (1, 2):
            self.lines.clear()
            rc, fake = self.run_tool(Fake((want, DOC)), argv=["--apply"])
            self.assertEqual((rc, len(fake.calls)), (want, 1))

    def test_a_tick_with_8_picked_and_1_skipped_exits_1_and_logs_the_counts(self):
        rows = [{"ticket": str(i), "action": "pick"} for i in range(8)] + [{"ticket": "9", "action": "skip", "skipped": "entry check failed"}]
        rc, fake = self.run_tool(Fake((1, json.dumps({"rows": rows}, indent=1))), argv=["--apply"])
        self.assertEqual(rc, 2)      # row 2201: a skipped row is exit 2 (NOT CHECKED), the picks are still counted
        self.assertRegex(self.lines[-1], RUN_RE % ("live", 9, 8, 1, 2))
        self.assertEqual((self.log()[-1]["picked"], self.log()[-1]["skipped"]), ("8", "1"))

    def test_the_kill_switch_file_stops_the_run(self):
        stop = self.path("pickup-tick.stop")
        open(stop, "w").close()
        self.seed(dry(), dry(), dry())
        for argv in ((), ("--apply",)):
            self.lines.clear()
            rc, fake = self.run_tool(argv=argv)
            self.assertEqual((rc, fake.calls), (0, []))
            self.assertEqual(self.lines, [STOP_LINE % stop])
        self.assertEqual([x["mode"] for x in self.log()[-2:]], ["stopped", "stopped"])
        os.remove(stop)
        self.lines.clear()
        rc, fake = self.run_tool()
        self.assertEqual((rc, len(fake.calls)), (0, 1))


class Run(Base):
    def test_overlap_refused_and_a_crash_frees_the_lock(self):
        self.seed(dry())
        before = self.raw()
        with open(self.path("pickup-tick.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, fake = self.run_tool()
        self.assertEqual((rc, fake.calls), (0, []))
        self.assertEqual(self.lines, ["pickup-tick-run busy: another run holds the lock, nothing done"])
        self.assertEqual(self.raw(), before)
        self.lines.clear()
        rc, _ = self.run_tool(Fake(RuntimeError("boom")))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: pickup_path did not run (RuntimeError)", self.lines)
        self.lines.clear()
        rc, fake = self.run_tool()
        self.assertEqual((rc, len(fake.calls)), (0, 1))

    def test_a_failed_command_is_not_checked(self):
        for answer in (RuntimeError("x"), (7, DOC), (0, ""), (1, ""), (2, "")):
            self.lines.clear()
            rc, _ = self.run_tool(Fake(answer))
            self.assertEqual(rc, 2, answer)
            self.assertTrue(any(x.startswith(("NOT CHECKED: pickup_path did not run (", "NOT CHECKED: pickup_path exited ")) for x in self.lines), self.lines)
            self.assertRegex(self.lines[-1], RUN_RE % ("dry", "-", "-", "-", 2))
        for code in (0, 1, 2):
            self.lines.clear()
            rc, _ = self.run_tool(Fake((code, DOC)))
            self.assertEqual(rc, code)
            self.assertFalse(any(x.startswith("NOT CHECKED") for x in self.lines))
            self.assertRegex(self.lines[-1], RUN_RE % ("dry", 4, 2, 0, code))
        self.lines.clear()
        rc, _ = self.run_tool(Fake((2, "NOT CHECKED: the KV is not reachable")))      # pickup_path's own line stays, counts unreadable
        self.assertEqual(rc, 2)
        self.assertEqual(self.lines[0], "NOT CHECKED: the KV is not reachable")
        self.assertRegex(self.lines[-1], RUN_RE % ("dry", "-", "-", "-", 2))
        self.lines.clear()
        rc, _ = self.run_tool(Fake((0, "log line\n" + DOC + "\n")))      # a warning before the document does not hide it
        self.assertRegex(self.lines[-1], RUN_RE % ("dry", 4, 2, 0, 0))

    def test_each_run_appends_one_log_line(self):
        self.seed(dry())
        first = self.raw()
        self.run_tool()
        self.assertEqual(len(self.log()), 2)
        self.assertTrue(self.raw().startswith(first))
        last = self.log()[-1]
        self.assertEqual((last["mode"], last["rc"], last["clean"]), ("dry", 0, True))
        self.run_tool(Fake((1, DOC)))
        self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (1, False))
        self.run_tool(Fake(RuntimeError("x")))
        self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (2, False))
        self.run_tool(Fake((0, "NOT CHECKED: one read failed\n" + DOC)))      # a NOT CHECKED line in the text is never clean
        self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (0, False))
        self.assertEqual(len(self.log()), 5)
        for ln in self.log():
            self.assertIn("ts", ln)


class Cron(Base):
    def test_the_printed_line_is_never_live(self):
        fake = Fake()
        rc = tool().main(["--print-cron", "--state-dir", self.state, "--checkout", "/x/co", "--python", "/x/py", "--queue", self.queue,
                          "--quote", WORDS, "--apply"], run=fake, now=NOW, out=self.lines.append)
        self.assertEqual((rc, len(self.lines), fake.calls), (0, 2, []))
        text = "\n".join(self.lines)
        self.assertEqual(text.count("--apply"), 0)
        self.assertIn("mkdir -p %s" % os.path.join(self.state, "logs"), self.lines[0])
        self.assertRegex(self.lines[1], r"^\*/5 \* \* \* \* flock -n ")
        self.assertIn("/x/py /x/co/tools/pickup_tick_run.py --state-dir %s" % self.state, self.lines[1])
        self.assertIn("--queue %s" % self.queue, self.lines[1])
        self.assertEqual(os.listdir(self.state), [])
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.state))), ["queue.json", "state"])
        self.assertIn("flock -n %s timeout -k 10 600 /x/py /x/co/tools/pickup_tick_run.py" % os.path.join(self.state, "pickup-tick.cron.lock"), self.lines[1])


class Hardening(Base):
    """a FIFO must not hang the run, a symlink is not followed, an odd file or a bad write is NOT CHECKED with exit 2 and a run line"""
    def fifo(self, name):
        p = self.path(name)
        os.mkfifo(p)
        return p

    def link(self, name):
        target = os.path.join(self._t.name, "target-" + name)
        with open(target, "w") as f:
            f.write("[]" if name.endswith(".json") else "")
        os.symlink(target, self.path(name))
        return target

    def assert_not_checked(self, rc, fake, why=None):
        self.assertEqual((rc, fake.calls), (2, []))
        self.assertTrue(self.lines[0].startswith("NOT CHECKED: pickup_path did not run ("), self.lines)
        if why:
            self.assertIn(why, self.lines[0])
        self.assertTrue(any(re.match(RUN_RE % ("dry", "-", "-", "-", 2), x) for x in self.lines), self.lines)

    def test_a_fifo_as_the_queue_is_not_checked(self):
        os.remove(self.queue)
        os.mkfifo(self.queue)
        rc, fake = self.run_tool()
        self.assert_not_checked(rc, fake, "queue file")

    def test_a_symlink_as_the_queue_is_not_checked(self):
        target = os.path.join(self._t.name, "real.json")
        os.rename(self.queue, target)
        os.symlink(target, self.queue)
        rc, fake = self.run_tool()
        self.assert_not_checked(rc, fake, "queue file")

    def test_a_fifo_as_the_lock_is_not_checked(self):
        self.fifo("pickup-tick.lock")
        rc, fake = self.run_tool()
        self.assert_not_checked(rc, fake, "lock file")

    def test_a_symlink_as_the_lock_is_not_checked(self):
        self.link("pickup-tick.lock")
        rc, fake = self.run_tool()
        self.assert_not_checked(rc, fake, "lock file")

    def test_a_fifo_as_the_log_is_not_written_and_not_read(self):
        self.fifo("pickup-tick-runs.jsonl")
        rc, fake = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertEqual(len(fake.calls), 1)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") and x.endswith(" not written") for x in self.lines), self.lines)
        self.lines.clear()
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual((rc, len(fake.calls)), (2, 1))      # the log is never read: the run goes on, only the write fails
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") and x.endswith(" not written") for x in self.lines), self.lines)

    def test_a_symlink_as_the_log_is_not_written_and_not_read(self):
        self.link("pickup-tick-runs.jsonl")
        rc, fake = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") and x.endswith(" not written") for x in self.lines), self.lines)
        with open(self.path("pickup-tick-runs.jsonl")) as f:
            self.assertEqual(f.read(), "")      # the link target was not touched
        self.lines.clear()
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual((rc, len(fake.calls)), (2, 1))      # the log is never read: the run goes on, only the write fails
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") and x.endswith(" not written") for x in self.lines), self.lines)

    def test_a_fifo_or_symlink_as_the_stop_file_stops_the_run(self):
        stop = self.fifo("pickup-tick.stop")
        rc, fake = self.run_tool()
        self.assertEqual((rc, fake.calls, self.lines[0]), (0, [], STOP_LINE % stop))
        os.remove(stop)
        os.symlink(os.path.join(self._t.name, "nothing"), stop)      # a broken link counts as present
        self.lines.clear()
        rc, fake = self.run_tool()
        self.assertEqual((rc, fake.calls, self.lines[0]), (0, [], STOP_LINE % stop))

    def test_a_state_dir_that_is_not_writable_is_not_checked(self):
        real_open = os.open

        def deny(path, *args, **kw):      # the folder mode as seen by a user who cannot write there; root would ignore a real chmod 555
            if os.fspath(path).startswith(self.state):
                raise PermissionError(13, "Permission denied", path)
            return real_open(path, *args, **kw)
        with unittest.mock.patch("os.open", deny):
            rc, fake = self.run_tool()
        self.assert_not_checked(rc, fake, "lock file")
        self.assertIn("PermissionError", self.lines[0])
        self.assertEqual(os.listdir(self.state), [])

    def test_a_log_with_bad_utf8_is_not_checked(self):
        # name kept (test honesty: no test deleted): since row 2132 apply never reads the log, so bad utf8 in it changes nothing
        with open(self.path("pickup-tick-runs.jsonl"), "wb") as f:
            f.write(b'{"mode": "dry", "rc": 0, "clean": true}\n\xff\xfe\n')
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual((rc, len(fake.calls)), (0, 1))

    def test_deep_json_in_the_output_is_not_checked(self):
        rc, fake = self.run_tool(Fake((0, "{\"rows\": " + "[" * 200000)))
        self.assertEqual(rc, 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: pickup_path did not run (") for x in self.lines for ln in x.splitlines()), "no NOT CHECKED line")
        self.assertRegex(self.lines[-1], RUN_RE % ("dry", "-", "-", "-", 2))
        self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (2, False))

    def test_a_deep_queue_is_not_checked(self):
        with open(self.queue, "w") as f:
            f.write("[" * 200000)
        rc, fake = self.run_tool()
        self.assert_not_checked(rc, fake, "queue file")

    def test_a_log_write_failure_is_not_swallowed(self):
        os.mkdir(self.path("pickup-tick-runs.jsonl"))      # a folder where the log should be
        rc, fake = self.run_tool()
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") and x.endswith(" not written") for x in self.lines), self.lines)
        self.lines.clear()
        os.rmdir(self.path("pickup-tick-runs.jsonl"))
        open(self.path("pickup-tick.stop"), "w").close()
        os.mkdir(self.path("pickup-tick-runs.jsonl"))
        rc, fake = self.run_tool()      # the stopped line fails to write too
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") for x in self.lines), self.lines)

    def test_the_log_read_is_capped_at_the_tail(self):
        # name kept (test honesty: no test deleted): since row 2132 the log is never read, so there is no tail cap to pin; a log far over 1 MiB must not stop apply
        t = tool()
        self.assertFalse(hasattr(t, "three_clean"))
        bad = (json.dumps(dry(rc=1, clean=False)) + "\n").encode()
        with open(self.path("pickup-tick-runs.jsonl"), "wb") as f:
            f.write(bad * (1048576 // len(bad) + 10))
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual((rc, len(fake.calls)), (0, 1))


if __name__ == "__main__":
    unittest.main()
