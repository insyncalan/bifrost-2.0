"""Row 1925: tools/pickup_tick_run.py, the scheduled caller of tools/pickup_path.py --kv.
The subprocess call and the clock are handed in; nothing real is started: no pickup_path, no KV, no Dum-E, no crontab, no real clock."""
import datetime
import fcntl
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

NOW = datetime.datetime(2026, 12, 2, 16, 40, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
WORDS = "pickup 1 and 2, as relayed 02-12 16:40"
DOC = json.dumps({"head": "a" * 40, "submitted": False, "applied": False, "queue_lines": [], "not_checked_reads": [],
                  "rows": [{"ticket": "1", "action": "pick"}, {"ticket": "2", "action": "skip"}, {"ticket": "3", "action": "resume"}, {"ticket": "4", "action": "pick"}]}, indent=1)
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


class Base(unittest.TestCase):
    def setUp(self):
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
        self.assertRegex(self.lines[-1], RUN_RE % ("live", 4, 2, 1, 0))
        for quote in (None, "", "   "):
            self.lines.clear()
            rc, fake = self.run_tool(argv=["--apply"], quote=quote)
            self.assertEqual((rc, fake.calls), (2, []))
            self.assertTrue(self.lines[0].startswith("REFUSED: --apply needs --quote"), self.lines)


class Guard(Base):
    def test_apply_needs_three_clean_dry_runs(self):
        refused = [
            [],
            [dry(), dry()],
            [dry(), dry(rc=1, clean=False), dry()],
            [dry(), dry(), {"ts": "x", "mode": "apply", "rc": 0, "clean": False}],
            [dry(), dry(), dry(clean=False)],
        ]
        for entries in refused:
            self.lines.clear()
            if os.path.exists(self.path("pickup-tick-runs.jsonl")):
                os.remove(self.path("pickup-tick-runs.jsonl"))
            if entries:
                self.seed(*entries)
            before = self.log()
            rc, fake = self.run_tool(argv=["--apply"])
            self.assertEqual((rc, fake.calls), (2, []), entries)
            self.assertEqual(self.lines[0], "REFUSED: --apply needs 3 clean dry runs in a row")
            self.assertEqual(self.log(), before)
        os.remove(self.path("pickup-tick-runs.jsonl"))
        self.seed(dry(rc=1, clean=False), dry(), dry(), dry())      # the last 3 count
        self.lines.clear()
        rc, fake = self.run_tool(argv=["--apply"])
        self.assertEqual((rc, len(fake.calls)), (0, 1))
        self.assertIn("--apply", fake.calls[0][0])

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
            self.assertTrue(any(x.startswith("NOT CHECKED: pickup_path did not run (") for x in self.lines), self.lines)
            self.assertRegex(self.lines[-1], RUN_RE % ("dry", "-", "-", "-", 2))
        for code in (0, 1, 2):
            self.lines.clear()
            rc, _ = self.run_tool(Fake((code, DOC)))
            self.assertEqual(rc, code)
            self.assertFalse(any(x.startswith("NOT CHECKED") for x in self.lines))
            self.assertRegex(self.lines[-1], RUN_RE % ("dry", 4, 2, 1, code))
        self.lines.clear()
        rc, _ = self.run_tool(Fake((2, "NOT CHECKED: the KV is not reachable")))      # pickup_path's own line stays, counts unreadable
        self.assertEqual(rc, 2)
        self.assertEqual(self.lines[0], "NOT CHECKED: the KV is not reachable")
        self.assertRegex(self.lines[-1], RUN_RE % ("dry", "-", "-", "-", 2))
        self.lines.clear()
        rc, _ = self.run_tool(Fake((0, "log line\n" + DOC + "\n")))      # a warning before the document does not hide it
        self.assertRegex(self.lines[-1], RUN_RE % ("dry", 4, 2, 1, 0))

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
        self.assertRegex(self.lines[1], r"^\d+ \* \* \* \* flock -n ")
        self.assertIn("/x/py /x/co/tools/pickup_tick_run.py --state-dir %s" % self.state, self.lines[1])
        self.assertIn("--queue %s" % self.queue, self.lines[1])
        self.assertEqual(os.listdir(self.state), [])
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.state))), ["queue.json", "state"])


if __name__ == "__main__":
    unittest.main()
