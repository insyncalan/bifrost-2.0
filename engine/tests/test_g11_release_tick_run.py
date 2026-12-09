"""Row 1921: tools/release_tick_run.py, the scheduled runner of tools/release_tick.py --kv --cut (shadow first, then live).
The subprocess call and the clock are handed in; nothing real is started, no KV, no GitHub, no crontab. AP6 drives the real tick over a fake bucket and a fake guard."""
import datetime
import fcntl
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import test_g11_release_apply as ra  # noqa: E402

NOW = datetime.datetime(2026, 12, 2, 12, 20, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
CLEAN = "WOULD event 1 RELEASE_CHECK_PASSED v2.0.1\nrelease_cut kv dry-run tag=v2.0.1 writes=0 events=1 requests=0 publish=none filings=0 alerts=0 not_checked=0 kv_not_checked=0"


def tool():
    import release_tick_run
    return release_tick_run


class Fake:
    """The handed-in subprocess call: records (argv, timeout); answers (rc, text), or raises when `answer` is an exception."""
    def __init__(self, answer=(0, CLEAN)):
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
        self.lines = []

    def cut_file(self):
        with open(os.path.join(self.state, "cut.json"), "w") as f:
            json.dump(ra.CUT, f)

    def run_tool(self, fake=None, argv=()):
        fake = fake or Fake()
        rc = tool().main(["--state-dir", self.state, "--repo-dir", "/x/co"] + list(argv), run=fake, now=NOW, out=self.lines.append)
        return rc, fake


class Runner(Base):
    def test_default_mode_has_no_apply_and_no_send(self):
        self.cut_file()
        rc, fake = self.run_tool()
        self.assertEqual(len(fake.calls), 1)
        argv = fake.calls[0][0]
        self.assertEqual(argv[:3], ["python3", "/x/co/tools/release_tick.py", "--kv"])
        self.assertEqual(argv[argv.index("--cut") + 1], os.path.join(self.state, "cut.json"))
        self.assertEqual(argv[argv.index("--state") + 1], os.path.join(self.state, "release-tick.json"))
        self.assertNotIn("--apply", argv)
        self.assertNotIn("--send", argv)
        self.assertEqual(rc, 0)

    def test_shadow_run_writes_nothing(self):
        self.cut_file()
        rc, fake = self.run_tool()
        self.assertEqual(self.lines[0], CLEAN)
        self.assertEqual(self.lines[-1], "release-tick-run 2026-12-02 12:20 mode=dry exit=0 writes=0 kv_not_checked=0 clean=yes")
        self.assertEqual(sorted(os.listdir(self.state)), ["cut.json", "release-tick-run.lock"])      # the runner writes no state of its own
        self.cut_file()
        rc, _ = self.run_tool(Fake((0, CLEAN.replace("writes=0", "writes=2"))))      # a dry run that reports a write is not clean
        self.assertTrue(self.lines[-1].endswith("writes=2 kv_not_checked=0 clean=no"), self.lines[-1])

    def test_held_lock_starts_nothing(self):
        self.cut_file()
        with open(os.path.join(self.state, "release-tick-run.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, fake = self.run_tool()
        self.assertEqual((rc, fake.calls, len(self.lines)), (0, [], 1))
        self.assertIn("another run holds the lock", self.lines[0])

    def test_missing_cut_file_is_not_checked(self):
        rc, fake = self.run_tool()
        self.assertEqual((rc, fake.calls), (2, []))
        self.assertEqual(self.lines[0], "not run: the cut file is not readable")
        self.assertIn("exit=2", self.lines[-1])
        self.assertIn("clean=no", self.lines[-1])

    def test_kv_down_is_not_checked(self):
        self.cut_file()
        rc, _ = self.run_tool(Fake((2, "NOT CHECKED: the KV is not reachable, nothing written")))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: the KV is not reachable, nothing written", self.lines)
        self.assertTrue(self.lines[-1].endswith("exit=2 writes=- kv_not_checked=- clean=no"), self.lines[-1])
        for boom in (OSError("x"), ImportError("nats")):
            self.lines.clear()
            rc, _ = self.run_tool(Fake(boom))
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: release tick did not finish: %s" % type(boom).__name__, self.lines)
        self.assertEqual(sorted(os.listdir(self.state)), ["cut.json", "release-tick-run.lock"])


class Cron(Base):
    def test_print_cron_line(self):
        fake = Fake()
        rc = tool().main(["--print-cron", "--state-dir", self.state, "--repo-dir", "/x/co", "--python", "/x/py"], run=fake, now=NOW, out=self.lines.append)
        self.assertEqual((rc, len(self.lines), fake.calls), (0, 2, []))
        self.assertEqual(self.lines[0], "# once, by hand, before installing the line below: mkdir -p %s" % os.path.join(self.state, "logs"))
        line = self.lines[1]
        self.assertTrue(line.startswith("20 * * * * flock -n %s " % os.path.join(self.state, "release-tick-run.cron.lock")), line)
        self.assertIn("/x/py /x/co/tools/release_tick_run.py --state-dir %s --repo-dir /x/co" % self.state, line)
        self.assertTrue(line.endswith(">> %s 2>&1 || echo \"NOT CHECKED: release-tick did not run or did not finish (lock held, timeout or error)\" >> %s" % (os.path.join(self.state, "logs", "release-tick.out"), os.path.join(self.state, "logs", "release-tick.out"))), line)
        self.assertNotIn("CRON_TZ", line)
        self.assertNotIn("--apply", "\n".join(self.lines))
        self.assertEqual(os.listdir(self.state), [])
        tool().main(["--print-cron", "--state-dir", self.state, "--repo-dir", "/x/co"], out=self.lines.append)
        self.assertIn(" python3 /x/co/tools/release_tick_run.py ", self.lines[-1])


class Doc(unittest.TestCase):
    def test_install_doc_says_when_a_shadow_run_is_clean(self):
        text = Path(ROOT, "docs", "release-tick-install.md").read_text()
        self.assertGreaterEqual(text.count("writes=0"), 1)
        for pin in ("kv_not_checked=0", "exit 0", "3 clean", "different hours", "20 * * * *", "release-tick.apply", "wo/venv/bin/python", "release-send.jsonl", "NOT CHECKED"):
            self.assertIn(pin, text)
        for word in ("deadline", "by midnight", "finish by"):
            self.assertNotIn(word, text.lower())


class Apply(ra.Base):
    """AP5 with the handed-in call; AP6 and the refusal with the real tick."""
    def runner(self, with_file, fake=None):
        os.makedirs(os.path.join(self.d.name, "st"), exist_ok=True)
        st = os.path.join(self.d.name, "st")
        with open(os.path.join(st, "cut.json"), "w") as f:
            json.dump(ra.CUT, f)
        os.utime(os.path.join(st, "cut.json"), (NOW.timestamp(), NOW.timestamp()))      # 2256: the file time is the test's now, not the real clock
        flag = os.path.join(st, "release-tick.apply")
        if with_file:
            open(flag, "w").close()
        elif os.path.exists(flag):
            os.remove(flag)
        fake = fake or Fake()
        tool().main(["--state-dir", st, "--repo-dir", "/x/co"], run=fake, now=NOW, out=lambda s: None)
        return st, fake.calls[0][0]

    def test_apply_file_adds_apply_and_send(self):
        st, argv = self.runner(True)
        self.assertEqual(argv[-3:], ["--apply", "--send", os.path.join(st, "release-send.jsonl")])
        self.assertEqual(argv.count("--apply"), 1)

    def test_removing_apply_file_returns_to_dry(self):
        self.runner(True)
        st, argv = self.runner(False)
        self.assertNotIn("--apply", argv)
        self.assertNotIn("--send", argv)

    def test_apply_needs_cut_state_and_send(self):
        for args in (["--state", self.state, "--send", self.send], ["--cut", self.cut(), "--send", self.send], ["--cut", self.cut(), "--state", self.state]):
            err, out = io.StringIO(), []
            with mock.patch.object(ra.kv_ledger, "open_live", side_effect=AssertionError("opened")), mock.patch("sys.stderr", err):
                rc = ra.rt.main(["--kv", "--apply"] + args, out=out.append, git=ra.Git())
            self.assertEqual(rc, 2, args)
            self.assertIn("NOT CHECKED: --kv --apply needs --cut, --state and --send FILE, nothing opened", err.getvalue())
        self.assertFalse(os.path.exists(self.send))

    def test_rerun_writes_nothing(self):
        self.kvl({"1": ra.row(5), "2": ra.row(5, sha=ra.SHA2)})
        git = ra.Git(notin=[ra.SHA2])
        rc, out, err = self.apply(git)
        first = len(self.guard.writes)
        self.assertGreater(first, 0)
        sent = self.sent()
        self.reopen()
        rc, out, err = self.apply(git)      # same state file, same rows
        self.assertIn("writes=0", out[-1])
        self.assertEqual((len(self.guard.writes), self.sent()), (first, sent))


if __name__ == "__main__":
    unittest.main()
