"""Plan row 1926 (G11), part B: tools/exit_tick_run.py (the scheduled wrapper of tools/exit_tick.py). Runner, clock and state folder are injected fakes;
nothing real is started: no tool process, no KV, no Dum-E, no wo.py, no crontab, no real clock."""
import datetime
import fcntl
import json
import os
import signal
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import exit_tick_run  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 2, 9, 14, tzinfo=DUBAI)


def fresh_inputs(sd, names=("exit-facts.json", "exit-tickets.json")):
    for n in names:
        p = os.path.join(sd, n)
        Path(p).write_text('{"1": 1}')
        os.utime(p, (NOW.timestamp(), NOW.timestamp()))


class FakeRunner:
    def __init__(self, rc=0, text=None, exc=None):
        self.rc, self.exc, self.calls = rc, exc, []
        self.text = "exit_tick tickets=2 checked=1 jobs=1 written=0 not_checked=0" if text is None else text

    def __call__(self, cmd):
        self.calls.append(list(cmd))
        if self.exc:
            raise self.exc
        return self.rc, self.text


class Run(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []

    def p(self, n):
        return os.path.join(self.sd, n)

    def go(self, args, runner=None):
        runner = runner or FakeRunner()
        rc = exit_tick_run.main(["--state-dir", self.sd] + args, runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, runner

    def seed(self, entries):
        Path(self.p("exit-tick-runs.jsonl")).write_text("".join(json.dumps(e) + "\n" for e in entries))

    def log(self):
        f = self.p("exit-tick-runs.jsonl")
        return [json.loads(x) for x in Path(f).read_text().splitlines()] if os.path.isfile(f) else []

    def test_the_wrapper_gates(self):
        D = {"ts": "2026-12-02 09:14", "mode": "dry", "rc": 0, "summary": "s"}
        refused = "REFUSED: --apply needs 3 clean dry runs in a row"
        fresh_inputs(self.sd)
        # 4 refused cases: empty log, 2 clean, a middle rc 1, the last an apply run
        for seed in ([], [D, D], [D, dict(D, rc=1), D], [D, D, dict(D, mode="apply")]):
            self.out.clear()
            self.seed(seed)
            rc, r = self.go(["--apply"])
            self.assertEqual(rc, 2, seed)
            self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", r.calls[0])
            self.assertTrue(self.out[0].startswith(refused), self.out)
        # 1 allowed case: 3 clean dry runs; the command carries --apply
        self.out.clear()
        self.seed([D, D, D])
        rc, r = self.go(["--apply"])
        self.assertEqual(len(r.calls), 1)
        self.assertEqual(r.calls[0][-1], "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(self.log()[-1]["mode"], "apply")
        # a dry run never needs the log, and its command has no --apply
        self.out.clear()
        rc, r = self.go([])
        self.assertEqual((rc, "--apply" in r.calls[0]), (0, False))
        self.assertEqual(self.out[-1], "exit-tick-run 2026-12-02 09:14 tickets=2 checked=1 jobs=1 written=0 not_checked=0 exit=0")
        # the kill switch: nothing run, one line, exit 0, logged as 'stopped' (which is not a clean dry run)
        Path(self.p("exit-tick.stop")).write_text("")
        self.out.clear()
        rc, r = self.go([])
        self.assertEqual((rc, r.calls, self.out), (0, [], ["exit-tick-run stopped: %s is present, nothing run" % self.p("exit-tick.stop")]))
        self.assertEqual(self.log()[-1]["mode"], "stopped")
        rc, r = self.go(["--apply"])
        self.assertEqual((rc, r.calls), (0, []))                                                 # the stop file comes before the guards
        os.remove(self.p("exit-tick.stop"))
        # the lock: held = 0 runner calls, exit 0, the busy line
        self.out.clear()
        fd = os.open(self.p("exit-tick.lock"), os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            rc, r = self.go([])
        finally:
            os.close(fd)
        self.assertEqual((rc, r.calls, self.out), (0, [], ["exit-tick-run busy: another run holds the lock, nothing done"]))
        # a crash frees the lock; it is NOT CHECKED, exit 2, the counts are '-'
        self.out.clear()
        rc, r = self.go([], FakeRunner(exc=RuntimeError("boom")))
        self.assertEqual(rc, 2)
        self.assertEqual(self.out[0], "NOT CHECKED: exit_tick did not run (RuntimeError)")
        self.assertEqual(self.out[-1], "exit-tick-run 2026-12-02 09:14 tickets=- checked=- jobs=- written=- not_checked=- exit=2")
        fd = os.open(self.p("exit-tick.lock"), os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)                                           # would raise if the crash kept the lock
        os.close(fd)
        # a failed command (rc 2, a rc out of range, no summary line) is NOT CHECKED, never no change
        for runner, why in ((FakeRunner(rc=7), "(rc 7)"), (FakeRunner(text="nothing"), "(no summary line)"), (FakeRunner(rc=2, text="REFUSED: x"), "(no summary line)")):
            self.out.clear()
            rc, _ = self.go([], runner)
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: exit_tick did not run %s" % why, self.out)
        # the tool's own REFUSED line and a not_checked count pass through; rc 2 stays 2
        self.out.clear()
        rc, _ = self.go([], FakeRunner(rc=2, text="NOT CHECKED: ticket 1: x\nexit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1"))
        self.assertEqual(rc, 2)
        self.assertEqual(self.out[0], "NOT CHECKED: ticket 1: x")
        self.assertTrue(self.out[-1].endswith("tickets=1 checked=0 jobs=0 written=0 not_checked=1 exit=2"))
        # a refused --apply with a bad state dir
        self.assertEqual(exit_tick_run.main(["--state-dir", self.p("nope")], runner=FakeRunner(), out=self.out.append), 2)

    def test_a_relative_state_dir_is_made_absolute_against_the_wrappers_cwd(self):
        # the tool runs with cwd = the checkout, so a relative path handed on as it is would name another folder: the wrapper resolves it first
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(os.path.dirname(self.sd))
        rel = os.path.basename(self.sd)
        runner = FakeRunner()
        rc = exit_tick_run.main(["--state-dir", rel, "--tickets", "t.json"], runner=runner, now=lambda: NOW, out=self.out.append)
        self.assertEqual(rc, 0, self.out)
        cmd = runner.calls[0]
        base = os.path.realpath(self.sd)
        self.assertEqual(os.path.realpath(cmd[cmd.index("--done") + 1]), os.path.join(base, "exit-done.json"))
        self.assertEqual(os.path.realpath(cmd[cmd.index("--facts") + 1]), os.path.join(base, "exit-facts.json"))
        self.assertEqual(os.path.realpath(cmd[cmd.index("--tickets") + 1]), os.path.join(os.path.realpath(os.getcwd()), "t.json"))
        self.assertTrue(all(os.path.isabs(cmd[cmd.index(f) + 1]) for f in ("--done", "--facts", "--tickets")), cmd)
        self.assertTrue(os.path.isfile(os.path.join(self.sd, "exit-tick-runs.jsonl")))        # the log is in the folder named
        out = []
        self.assertEqual(exit_tick_run.main(["--print-cron", "--state-dir", rel], out=out.append), 0)
        self.assertIn(" --state-dir " + os.path.join(os.getcwd(), rel), out[1])             # the printed cron line is absolute too

    def test_the_wrapper_never_starts_the_real_tool(self):
        cmd = exit_tick_run.build_command("python3", False, "S", "S/t.json", "S/f.json")
        self.assertEqual(cmd[:2], ["python3", exit_tick_run.TOOL])
        self.assertEqual(exit_tick_run.build_command("python3", True, "S", "S/t.json", "S/f.json")[-1], "--apply")


class Cron(unittest.TestCase):
    def test_the_printed_line_is_never_live(self):
        out = []
        for extra in ([], ["--python", "/usr/bin/python3", "--checkout", "/srv/b", "--logs-dir", "/srv/l"]):
            out.clear()
            with mock.patch("os.open") as o_open, mock.patch("os.mkdir") as o_mkdir, mock.patch("os.makedirs") as o_mk, mock.patch("builtins.open") as b_open, \
                    mock.patch("subprocess.run") as sub, mock.patch("subprocess.Popen") as pop, mock.patch("os.system") as osys:
                rc = exit_tick_run.main(["--print-cron", "--state-dir", "/nonexistent-state"] + extra, out=out.append)
            for m in (o_open, o_mkdir, o_mk, b_open, sub, pop, osys):                              # installs and writes nothing: no file opened, no folder made, no process
                self.assertEqual(m.mock_calls, [])
            self.assertEqual(rc, 0)
            self.assertEqual(len(out), 2)
            self.assertTrue(out[0].startswith("# once, by hand"))
            self.assertIn("* * * * timeout -k 10 600 flock -n ", out[1])           # a hung run is killed: SIGTERM at 600 s, SIGKILL 10 s later
            self.assertIn("flock -n", out[1])
            self.assertIn("exit_tick_run.py", out[1])
            self.assertEqual("\n".join(out).count("--apply"), 0)                                 # never live
        self.assertFalse(os.path.exists("/nonexistent-state"))
        out.clear()
        self.assertEqual(exit_tick_run.main(["--print-cron", "--apply", "--state-dir", "/x"], out=out.append), 2)   # --print-cron never takes --apply
        self.assertEqual(out, ["REFUSED: --print-cron never takes --apply"])


class Guard(unittest.TestCase):
    """a hang fails the test (SIGALRM after 10 s) instead of hanging the suite"""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []
        old = signal.signal(signal.SIGALRM, self._hung)
        signal.alarm(10)
        self.addCleanup(lambda: (signal.alarm(0), signal.signal(signal.SIGALRM, old)))

    @staticmethod
    def _hung(*_):
        raise AssertionError("HANG: a file open or read blocked")

    def p(self, n):
        return os.path.join(self.sd, n)

    def hostile(self, kind, name, content="{}"):
        """put a hostile thing at self.p(name): fifo | symlink (to a good file) | dir | deep (nested json) | utf8 (bad bytes) | big"""
        path = self.p(name)
        if kind == "fifo":
            os.mkfifo(path)
        elif kind == "symlink":
            Path(self.p("target-" + name)).write_text(content)
            os.symlink(self.p("target-" + name), path)
        elif kind == "dir":
            os.mkdir(path)
        elif kind == "deep":
            Path(path).write_text("[" * 200000 + "]" * 200000)
        elif kind == "utf8":
            Path(path).write_bytes(b'{"a": "\xff\xfe"}')
        return path


HOSTILE = ("fifo", "symlink", "dir")


class RunHostile(Guard):
    def go(self, args=(), runner=None):
        signal.alarm(10)
        runner = runner or FakeRunner()
        rc = exit_tick_run.main(["--state-dir", self.sd] + list(args), runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, runner

    CLEAN = {"ts": "2026-12-02 09:14", "mode": "dry", "rc": 0, "summary": "s"}

    def seed(self, entries):
        Path(self.p("exit-tick-runs.jsonl")).write_text("".join(json.dumps(e) + "\n" for e in entries))

    def assert_not_checked_run(self, rc, runner):
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(runner.calls, [])
        self.assertTrue(self.out[0].startswith("NOT CHECKED: exit_tick did not run ("), self.out)
        self.assertIn("exit-tick-run 2026-12-02 09:14 tickets=- checked=- jobs=- written=- not_checked=- exit=2", self.out)    # (a run log that cannot be written adds its own line after it)

    def test_a_lock_that_is_a_fifo_a_symlink_or_a_folder(self):
        for kind in HOSTILE:
            with self.subTest(kind=kind):
                self.out.clear()
                lp = self.p("exit-tick.lock")
                if os.path.islink(lp) or os.path.isfile(lp):
                    os.remove(lp)
                elif os.path.isdir(lp):
                    os.rmdir(lp)
                self.hostile(kind, "exit-tick.lock")
                rc, r = self.go()
                self.assert_not_checked_run(rc, r)
                for f in os.listdir(self.sd):
                    if f.startswith("target-") or f == "exit-tick.lock":
                        fp = self.p(f)
                        if os.path.islink(fp):
                            os.remove(fp)
                        elif os.path.isdir(fp):
                            os.rmdir(fp)
                        elif stat.S_ISFIFO(os.lstat(fp).st_mode) or f.startswith("target-"):
                            os.remove(fp)

    def test_the_state_dir_is_read_only(self):
        real_open = os.open

        def read_only_dir(path, *a, **k):                          # the same refusal a chmod 555 folder gives, also to root
            if str(path).endswith(".lock"):
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, *a, **k)
        with mock.patch("os.open", side_effect=read_only_dir):
            rc, r = self.go()
        self.assert_not_checked_run(rc, r)
        self.assertFalse(os.path.exists(self.p("exit-tick.lock")))

    def test_a_log_that_is_a_fifo_a_symlink_or_a_folder(self):
        for kind in HOSTILE:
            with self.subTest(kind=kind):
                for f in os.listdir(self.sd):
                    fp = self.p(f)
                    (os.rmdir if os.path.isdir(fp) and not os.path.islink(fp) else os.remove)(fp)
                self.out.clear()
                self.hostile(kind, "exit-tick-runs.jsonl", content="")
                if kind == "symlink":
                    Path(self.p("target-exit-tick-runs.jsonl")).write_text("".join(json.dumps(self.CLEAN) + "\n" for _ in range(3)))
                before = Path(self.p("target-exit-tick-runs.jsonl")).read_bytes() if kind == "symlink" else b""
                rc, r = self.go(["--apply"])                                    # not 3 clean runs: a log that is not a regular file counts for nothing
                self.assertEqual(rc, 2, self.out)
                self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
                self.assertNotIn("--apply", r.calls[0])
                self.assertTrue(self.out[0].startswith("REFUSED: --apply needs 3 clean dry runs in a row"), self.out)
                self.out.clear()
                rc, r = self.go()                                               # a dry run: the command runs, the log write is refused and said so
                self.assertEqual(rc, 2, self.out)
                self.assertTrue(any(x.startswith("NOT CHECKED: run log ") for x in self.out), self.out)
                if kind == "symlink":
                    self.assertEqual(Path(self.p("target-exit-tick-runs.jsonl")).read_bytes(), before)

    def test_a_stop_file_with_a_log_that_cannot_be_written(self):
        Path(self.p("exit-tick.stop")).write_text("")
        os.mkfifo(self.p("exit-tick-runs.jsonl"))
        rc, r = self.go()
        self.assertEqual((rc, r.calls), (2, []))
        self.assertTrue(any(x.startswith("NOT CHECKED: run log ") for x in self.out), self.out)

    def test_the_log_write_failure_is_not_swallowed(self):
        real = os.write
        for fake in (mock.Mock(side_effect=OSError(28, "No space left on device")), mock.Mock(return_value=0)):
            with self.subTest(fake=fake):
                self.out.clear()
                with mock.patch("os.write", fake):
                    rc, r = self.go()
                self.assertEqual(len(r.calls), 1)
                self.assertEqual(rc, 2, self.out)
                self.assertTrue(any(x.startswith("NOT CHECKED: run log ") for x in self.out), self.out)
        self.assertIs(os.write, real)
        self.out.clear()
        rc, _ = self.go()                                                       # and with a healthy disk the same run is 0
        self.assertEqual(rc, 0)

    def test_bad_utf8_in_the_log(self):
        log = self.p("exit-tick-runs.jsonl")
        fresh_inputs(self.sd)
        good_lines = "".join(json.dumps(self.CLEAN) + "\n" for _ in range(3)).encode()
        Path(log).write_bytes(b'\xff\xfe\x80 bad\n' + good_lines)               # old garbage, then 3 clean: allowed
        rc, r = self.go(["--apply"])
        self.assertEqual((rc, len(r.calls)), (0, 1), self.out)
        Path(log).write_bytes(good_lines + b'\xff\xfe{"mode": "dry"}\n')       # the last line is bad bytes: not clean
        self.out.clear()
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
        self.assertNotIn("--apply", r.calls[0])
        self.assertTrue(self.out[0].startswith("REFUSED: --apply needs 3 clean"), self.out)
        Path(log).write_bytes(b"\xff" * 5000)                                    # nothing but bad bytes: a dry run still runs and logs
        self.out.clear()
        rc, r = self.go()
        self.assertEqual((rc, len(r.calls)), (0, 1))

    def test_nested_json_in_the_log_or_from_the_runner(self):
        log = self.p("exit-tick-runs.jsonl")
        deep = ("[" * 200000 + "]" * 200000).encode() + b"\n"
        Path(log).write_bytes(b"".join([json.dumps(self.CLEAN).encode() + b"\n"] * 2) + deep)
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
        self.assertNotIn("--apply", r.calls[0])
        self.assertTrue(self.out[0].startswith("REFUSED: --apply needs 3 clean"), self.out)
        self.out.clear()
        rc, r = self.go([], FakeRunner(exc=RecursionError("deep")))
        self.assertEqual(rc, 2)
        self.assertEqual(self.out[0], "NOT CHECKED: exit_tick did not run (RecursionError)")
        self.out.clear()
        rc, r = self.go([], FakeRunner(rc=0, text="[" * 1000000))              # tool output that is nested junk: no summary line
        self.assertEqual(rc, 2)
        self.assertEqual(self.out[0], "NOT CHECKED: exit_tick did not run (no summary line)")

    def test_an_unexpected_crash_is_not_checked_with_a_run_line(self):
        with mock.patch.object(exit_tick_run, "clean_dry_runs", side_effect=RuntimeError("boom")):
            rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(self.out[0], "NOT CHECKED: exit_tick did not run (RuntimeError)")
        self.assertEqual(self.out[-1], "exit-tick-run 2026-12-02 09:14 tickets=- checked=- jobs=- written=- not_checked=- exit=2")

    def test_the_log_read_is_capped_from_the_end(self):
        log = self.p("exit-tick-runs.jsonl")
        cap = exit_tick_run.LOG_TAIL_BYTES
        fresh_inputs(self.sd)
        self.assertLessEqual(cap, 1 << 20)
        bad = json.dumps(dict(self.CLEAN, rc=1)) + "\n"
        clean = json.dumps(self.CLEAN) + "\n"
        pad = bad * ((2 * cap) // len(bad) + 1)                                   # more than 2 caps of old failures in front
        Path(log).write_text(pad + clean * 3)                                     # the last 3 are clean: allowed
        got = []
        real = os.read

        def counting(fd, n):
            b = real(fd, n)
            got.append(len(b))
            return b
        with mock.patch("os.read", counting):
            rc, r = self.go(["--apply"])
        self.assertEqual((rc, len(r.calls)), (0, 1), self.out)
        self.assertLessEqual(sum(got), cap + 65536)                                # a constant number of bytes, not the 2 MiB
        Path(log).write_text(clean * 3 + pad + clean * 2)                         # 3 clean far back, then failures, then 2 clean: refused
        self.out.clear()
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
        self.assertNotIn("--apply", r.calls[0])
        Path(log).write_text(clean * 3 + "x" * (2 * cap))                          # one huge last line with no newline: not clean
        self.out.clear()
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(r.calls), 1)      # row 2346: the DRY command runs once, never an apply
        self.assertNotIn("--apply", r.calls[0])

    def test_a_lone_surrogate_in_the_tool_output_prints_safely(self):
        rc, r = self.go([], FakeRunner(rc=2, text="NOT CHECKED: ticket \ud800x: y\nexit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1"))
        self.assertEqual(rc, 2)
        for line in self.out:
            line.encode("utf-8")
        self.assertTrue(self.out[-1].endswith("exit=2"))

    def test_the_default_run_time_is_inside_the_cron_timeout(self):
        self.assertLess(exit_tick_run.DEFAULT_TIMEOUT, 600)


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
