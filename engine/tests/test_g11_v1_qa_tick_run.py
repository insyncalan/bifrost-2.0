"""Plan row 1989 (G11, N7a): tools/qa_tick_run.py, the scheduled wrapper of qa_tick, read_tick and reentry_tick. Runner, clock and state folder are injected fakes;
nothing real is started: no tool process, no KV, no GitHub, no wo.py, no crontab, no real clock."""
import contextlib
import datetime
import fcntl
import glob
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import qa_tick_run  # noqa: E402
from bifrost import heartbeat  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 3, 9, 31, tzinfo=DUBAI)
JOBS = ("qa_tick", "read_tick", "reentry_tick")
PY = "/opt/py/bin/python"
CLEAN = {"ts": "x", "job": "qa_tick", "mode": "dry", "rc": 0}


class FakeRunner:
    def __init__(self, rc=0, text="", exc=None):
        self.rc, self.text, self.exc, self.calls = rc, text, exc, []

    def __call__(self, cmd):
        self.calls.append(list(cmd))
        if self.exc:
            raise self.exc
        return self.rc, self.text


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        p = mock.patch.dict(os.environ, {"HOME": h.name})
        p.start()
        self.addCleanup(p.stop)
        old = signal.signal(signal.SIGALRM, self._hung)
        signal.alarm(20)
        self.addCleanup(lambda: (signal.alarm(0), signal.signal(signal.SIGALRM, old)))

    @staticmethod
    def _hung(*_):
        raise AssertionError("HANG: a file open or read blocked")

    def p(self, n):
        return os.path.join(self.sd, n)

    def go(self, job, args=(), runner=None):
        runner = runner if runner is not None else FakeRunner()
        rc = qa_tick_run.main(["--job", job, "--state-dir", self.sd, "--python", PY] + list(args), runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, runner

    def seed(self, job, entries):
        Path(self.p(job + "-runs.jsonl")).write_text("".join(json.dumps(e) + "\n" for e in entries))

    def log(self, job):
        f = self.p(job + "-runs.jsonl")
        return [json.loads(x) for x in Path(f).read_text().splitlines()] if os.path.isfile(f) else []


class Command(Base):
    def test_the_three_jobs_build_the_exact_command(self):
        sd = self.sd
        want = {"qa_tick": [PY, "tools/qa_tick.py", "--kv", "--facts", sd + "/qa-facts.json"],
                "read_tick": [PY, "tools/read_tick.py", "--kv"],
                "reentry_tick": [PY, "tools/reentry_tick.py", "--kv"]}
        for job in JOBS:
            rc, r = self.go(job)
            self.assertEqual(r.calls, [want[job]], job)
        # options are added only when given
        rc, r = self.go("qa_tick", ["--gh-facts", "/g"])
        self.assertEqual(r.calls[0], want["qa_tick"] + ["--gh-facts", "/g"])
        rc, r = self.go("read_tick", ["--facts-dir", "/f"])
        self.assertEqual(r.calls[0], want["read_tick"] + ["--facts-dir", "/f"])
        rc, r = self.go("reentry_tick", ["--lead", "stark", "--have", "3", "--limit", "5"])
        self.assertEqual(r.calls[0], want["reentry_tick"] + ["--lead", "stark", "--have", "3", "--limit", "5"])
        # reentry: the queue and facts files are added when they exist, or when given
        Path(self.p("reentry-queue.json")).write_text("{}")
        Path(self.p("reentry-facts.json")).write_text("{}")
        rc, r = self.go("reentry_tick")
        self.assertEqual(r.calls[0], want["reentry_tick"] + ["--queue", sd + "/reentry-queue.json", "--facts", sd + "/reentry-facts.json"])
        rc, r = self.go("reentry_tick", ["--queue", "/q.json", "--facts", "/f.json"])
        self.assertEqual(r.calls[0], want["reentry_tick"] + ["--queue", "/q.json", "--facts", "/f.json"])
        # an unknown or missing job is exit 2 with usage, nothing run
        for argv in (["--job", "nope", "--state-dir", sd], ["--state-dir", sd]):
            r = FakeRunner()
            with contextlib.redirect_stderr(io.StringIO()) as err:
                rc = qa_tick_run.main(argv, runner=r, out=self.out.append)
            self.assertEqual((rc, r.calls), (2, []))
            self.assertIn("usage", err.getvalue())


class Heartbeat(Base):
    def test_beat_key_of_each_tool_equals_the_job_name_and_is_in_jobs(self):
        for job in JOBS:
            src = Path(ROOT, "tools", job + ".py").read_text()
            keys = re.findall(r'heartbeat\.run\(\s*"(\w+)"', src)
            self.assertEqual(keys, [job], job)
            self.assertIn(job, heartbeat.JOBS)
        # the wrapper beats nothing of its own and starts the tool with the environment as it is (BIFROST_HEARTBEATS passes through)
        wsrc = Path(ROOT, "tools", "qa_tick_run.py").read_text()
        self.assertNotIn("heartbeat.run", wsrc)
        self.assertNotIn("heartbeat.beat", wsrc)
        done = subprocess.CompletedProcess([], 0, stdout=b"x\n", stderr=b"")
        with mock.patch("subprocess.run", return_value=done) as sub:
            rc, text = qa_tick_run.default_runner(PY, "/checkout", 5)([PY, "tools/qa_tick.py"])
        self.assertEqual((rc, text), (0, "x\n"))
        self.assertEqual(sub.call_count, 1)
        kw = sub.call_args.kwargs
        self.assertNotIn("env", kw)
        self.assertEqual(kw["cwd"], "/checkout")


class Cron(Base):
    def cron(self, job, extra=()):
        out = []
        with mock.patch("os.open") as o_open, mock.patch("os.mkdir") as o_mkdir, mock.patch("os.makedirs") as o_mk, mock.patch("builtins.open") as b_open, \
                mock.patch("subprocess.run") as sub, mock.patch("subprocess.Popen") as pop, mock.patch("os.system") as osys:
            rc = qa_tick_run.main(["--print-cron", "--job", job, "--state-dir", "/nonexistent-state", "--python", PY] + list(extra), out=out.append)
        for m in (o_open, o_mkdir, o_mk, b_open, sub, pop, osys):
            self.assertEqual(m.mock_calls, [])
        self.assertEqual(rc, 0)
        return out

    def test_cron_minute_equals_the_jobs_schedule_and_never_carries_apply(self):
        seen = []
        for job in JOBS:
            out = self.cron(job)
            self.assertEqual(len(out), 2, out)
            self.assertEqual(out[0], "# once, by hand, before installing the line below: mkdir -p /nonexistent-state/logs")
            minute = int(re.search(r"minute (\d+)", heartbeat.JOBS[job]["schedule"]).group(1))
            self.assertTrue(out[1].startswith("%d * * * * timeout -k 10 600 flock -n /nonexistent-state/%s.cron.lock " % (minute, job)), out[1])
            self.assertIn("--job %s" % job, out[1])
            self.assertIn("/nonexistent-state/logs/%s.out" % job, out[1])
            self.assertEqual("\n".join(out).count("--apply"), 0)
            seen.append(minute)
        self.assertEqual(seen, [31, 33, 43])
        self.assertFalse(os.path.exists("/nonexistent-state"))
        out = []
        self.assertEqual(qa_tick_run.main(["--print-cron", "--apply", "--job", "qa_tick", "--state-dir", "/x"], out=out.append), 2)
        self.assertEqual(out, ["REFUSED: --print-cron never takes --apply"])

    def test_minutes_do_not_clash_with_the_other_hourly_ticks(self):
        mine = [int(self.cron(j)[1].split()[0]) for j in JOBS]
        self.assertEqual(len(set(mine)), 3)
        self.assertFalse(set(mine) & {11, 14, 17, 20})
        self.assertFalse(set(mine) & {2, 7, 12, 17, 22, 27, 32, 37, 42, 47, 52, 57})      # the merge tick runs at 2-57/5
        others = set()
        for f in glob.glob(os.path.join(ROOT, "docs", "*.md")):
            if os.path.basename(f) == "qa-tick-install.md":
                continue
            for ln in Path(f).read_text().splitlines():
                m = re.match(r"^\s+(\d+) \* \* \* \* ", ln)
                if m:
                    others.add(int(m.group(1)))
        self.assertTrue({11, 14, 17, 20} <= others, others)
        self.assertFalse(set(mine) & others, others)


class Order(Base):
    def test_stop_guard_and_lock_come_before_the_runner(self):
        job = "qa_tick"
        # (1) stop file, even a symlink; the stop file comes before the guard
        for kind in ("file", "symlink"):
            self.out.clear()
            if kind == "file":
                Path(self.p("qa_tick.stop")).write_text("")
            else:
                os.remove(self.p("qa_tick.stop"))
                os.symlink("/nonexistent-target", self.p("qa_tick.stop"))
            rc, r = self.go(job, ["--apply"])
            self.assertEqual((rc, r.calls, self.out), (0, [], ["qa-tick-run stopped: %s is present, nothing run" % self.p("qa_tick.stop")]))
            self.assertEqual(self.log(job)[-1]["mode"], "stopped")
        os.remove(self.p("qa_tick.stop"))
        # (2) the guard: --apply without 3 clean dry runs
        for seed in ([], [CLEAN, CLEAN], [CLEAN, dict(CLEAN, rc=1), CLEAN], [CLEAN, CLEAN, dict(CLEAN, mode="apply")]):
            self.out.clear()
            self.seed(job, seed)
            rc, r = self.go(job, ["--apply"])
            self.assertEqual((rc, r.calls), (2, []), seed)
            self.assertEqual(self.out, ["REFUSED: --apply needs 3 clean dry runs in a row"])
        # (3) the lock
        self.out.clear()
        fd = os.open(self.p("qa_tick.lock"), os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            rc, r = self.go(job)
        finally:
            os.close(fd)
        self.assertEqual((rc, r.calls, self.out), (0, [], ["qa-tick-run busy: another run holds the lock, nothing done"]))
        # (4) the command, and the stop file of ONE job does not stop another
        Path(self.p("read_tick.stop")).write_text("")
        rc, r = self.go(job)
        self.assertEqual((rc, len(r.calls)), (0, 1))


class Apply(Base):
    def test_apply_reaches_qa_tick_read_tick_and_reentry_tick(self):
        for job in JOBS:
            self.seed(job, [dict(CLEAN, job=job)] * 3)
        rc, r = self.go("qa_tick", ["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(r.calls[0][-3:], ["--apply", "--state", self.p("qa-tick-state.json")])
        self.assertEqual(self.log("qa_tick")[-1]["mode"], "apply")
        rc, r = self.go("read_tick", ["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(r.calls[0], [PY, "tools/read_tick.py", "--kv", "--apply"])
        rc, r = self.go("reentry_tick", ["--apply"])      # #2111: allowed behind the same gate (see test_g11_v1_reentry_tick_apply.py)
        self.assertEqual(r.calls[0], [PY, "tools/reentry_tick.py", "--kv", "--apply"])
        # a dry run carries no --apply and no --state
        rc, r = self.go("qa_tick")
        self.assertNotIn("--apply", r.calls[0])
        self.assertNotIn("--state", r.calls[0])

    def test_stop_file_wins_over_an_open_apply_gate(self):
        job = "qa_tick"
        self.seed(job, [dict(CLEAN, job=job)] * 3)
        Path(self.p("qa_tick.stop")).write_text("")
        rc, r = self.go(job, ["--apply"])
        self.assertEqual((rc, r.calls), (0, []))
        self.assertEqual(self.out, ["qa-tick-run stopped: %s is present, nothing run" % self.p("qa_tick.stop")])
        log = self.log(job)
        self.assertEqual(len(log), 4)
        self.assertEqual(log[-1]["mode"], "stopped")
        self.assertEqual([e for e in log if e["mode"] == "apply"], [])

    def test_dry_run_ignores_a_stale_state_file(self):
        stale = b'{"stale": true}\n'
        Path(self.p("qa-tick-state.json")).write_bytes(stale)
        rc, r = self.go("qa_tick")
        self.assertEqual(rc, 0)
        self.assertEqual(r.calls[0].count("--apply"), 0)
        self.assertEqual(r.calls[0].count("--state"), 0)
        self.assertEqual(Path(self.p("qa-tick-state.json")).read_bytes(), stale)

    def test_apply_reaches_qa_tick_and_read_tick_and_is_refused_for_reentry(self):
        # name kept (test honesty: no test deleted); since #2111 reentry_tick is allowed too, see the test above
        for job in JOBS:
            self.seed(job, [dict(CLEAN, job=job)] * 3)
        rc, r = self.go("qa_tick", ["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(r.calls[0][-3:], ["--apply", "--state", self.p("qa-tick-state.json")])
        rc, r = self.go("read_tick", ["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(r.calls[0], [PY, "tools/read_tick.py", "--kv", "--apply"])


class ApplyStaysOpen(Base):
    """clark-plan #2113: after the first apply run the gate must stay open (dry,dry,dry,apply,apply allows apply)."""
    def entries(self, modes, rc_last=0):
        out = [dict(CLEAN, mode=m) for m in modes]
        out[-1]["rc"] = rc_last
        return out

    def test_dry_dry_dry_apply_apply_allows_apply(self):
        self.seed("qa_tick", self.entries(["dry", "dry", "dry", "apply", "apply"]))
        rc, r = self.go("qa_tick", ["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(r.calls), 1)
        self.assertEqual(self.log("qa_tick")[-1]["mode"], "apply")

    def test_apply_only_log_is_still_refused(self):
        self.seed("qa_tick", self.entries(["apply", "apply", "apply"]))
        rc, r = self.go("qa_tick", ["--apply"])
        self.assertEqual((rc, r.calls), (2, []))

    def test_failed_apply_closes_the_gate(self):
        self.seed("qa_tick", self.entries(["dry", "dry", "dry", "apply"], rc_last=2))
        rc, r = self.go("qa_tick", ["--apply"])
        self.assertEqual((rc, r.calls), (2, []))


class RunLine(Base):
    def test_run_line_log_line_and_bad_exit_code(self):
        rc, r = self.go("qa_tick", runner=FakeRunner(rc=1, text="REFUSED: a rule\nNOT CHECKED: x\nother"))
        self.assertEqual(rc, 1)
        self.assertEqual(self.out, ["REFUSED: a rule", "NOT CHECKED: x", "qa-tick-run 2026-12-03 09:31 job=qa_tick mode=dry exit=1 lines=3"])
        self.assertEqual(self.log("qa_tick"), [{"ts": "2026-12-03 09:31", "job": "qa_tick", "mode": "dry", "rc": 1}])
        self.out.clear()
        rc, r = self.go("read_tick", runner=FakeRunner(rc=0, text=""))
        self.assertEqual((rc, self.out), (0, ["qa-tick-run 2026-12-03 09:31 job=read_tick mode=dry exit=0 lines=0"]))
        # a bad exit code, a crash and a timeout are NOT CHECKED, exit 2, lines=-, never a traceback
        cases = ((FakeRunner(rc=7, text="x"), "rc 7"), (FakeRunner(rc=-9), "rc -9"), (FakeRunner(exc=RuntimeError("boom")), "RuntimeError"),
                 (FakeRunner(exc=subprocess.TimeoutExpired("c", 5)), "TimeoutExpired"))
        for runner, why in cases:
            self.out.clear()
            rc, _ = self.go("reentry_tick", runner=runner)
            self.assertEqual(rc, 2, why)
            self.assertEqual(self.out, ["NOT CHECKED: reentry_tick did not run (%s)" % why, "qa-tick-run 2026-12-03 09:31 job=reentry_tick mode=dry exit=2 lines=-"])
            self.assertEqual(self.log("reentry_tick")[-1], {"ts": "2026-12-03 09:31", "job": "reentry_tick", "mode": "dry", "rc": 2})
        # the lock is freed after a crash
        fd = os.open(self.p("reentry_tick.lock"), os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.close(fd)


class Hostile(Base):
    def clear(self):
        for f in os.listdir(self.sd):
            fp = self.p(f)
            (os.rmdir if os.path.isdir(fp) and not os.path.islink(fp) else os.remove)(fp)

    def make(self, kind, name):
        path = self.p(name)
        if kind == "fifo":
            os.mkfifo(path)
        elif kind == "symlink":
            Path(self.p("target-" + name)).write_text("")
            os.symlink(self.p("target-" + name), path)
        else:
            os.mkdir(path)

    def test_fifo_symlink_folder_and_bad_bytes_never_hang_or_trace(self):
        job = "qa_tick"
        for kind in ("fifo", "symlink", "dir"):
            # a lock that is not a regular file
            self.clear()
            self.out.clear()
            self.make(kind, "qa_tick.lock")
            rc, r = self.go(job)
            self.assertEqual((rc, r.calls), (2, []), kind)
            self.assertEqual(self.out[0], "NOT CHECKED: qa_tick did not run (lock file cannot be opened)")
            self.assertEqual(self.out[1], "qa-tick-run 2026-12-03 09:31 job=qa_tick mode=dry exit=2 lines=-")
            # a stop file that is a FIFO or a folder still stops (lexists), and never hangs
            self.clear()
            self.out.clear()
            self.make(kind, "qa_tick.stop")
            rc, r = self.go(job)
            self.assertEqual((rc, r.calls), (0, []), kind)
            # a log that is not a regular file: the run happens, the write is refused and said so; --apply is refused by the guard
            self.clear()
            self.out.clear()
            self.make(kind, "qa_tick-runs.jsonl")
            rc, r = self.go(job, ["--apply"])
            self.assertEqual((rc, r.calls), (2, []), kind)
            self.out.clear()
            rc, r = self.go(job)
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: run log %s not written" % self.p("qa_tick-runs.jsonl"), self.out)
        # a state dir that is not a folder
        self.clear()
        Path(self.p("file")).write_text("")
        self.out.clear()
        rc = qa_tick_run.main(["--job", job, "--state-dir", self.p("file")], runner=FakeRunner(), out=self.out.append)
        self.assertEqual((rc, self.out), (2, ["REFUSED: --state-dir %s is not a folder" % self.p("file")]))
        # a relative path is made absolute before the tool (cwd = checkout) starts
        self.clear()
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(os.path.dirname(self.sd))
        rel = os.path.basename(self.sd)
        r = FakeRunner()
        rc = qa_tick_run.main(["--job", job, "--state-dir", rel, "--facts", "f.json", "--gh-facts", "g"], runner=r, now=lambda: NOW, out=self.out.append)
        self.assertEqual(rc, 0)
        cmd = r.calls[0]
        self.assertTrue(all(os.path.isabs(cmd[cmd.index(f) + 1]) for f in ("--facts", "--gh-facts")), cmd)
        self.assertEqual(os.path.realpath(cmd[cmd.index("--facts") + 1]), os.path.join(os.path.realpath(os.getcwd()), "f.json"))
        self.assertTrue(os.path.isfile(self.p("qa_tick-runs.jsonl")))
        # bad UTF-8 in the tool output is replaced; a control character is made safe
        done = subprocess.CompletedProcess([], 0, stdout=b"NOT CHECKED: \xff\xfe bad\nREFUSED: a\nb\x1b[31m\n", stderr=b"")
        self.out.clear()
        with mock.patch("subprocess.run", return_value=done):
            rc = qa_tick_run.main(["--job", "read_tick", "--state-dir", self.sd], now=lambda: NOW, out=self.out.append)
        self.assertEqual(rc, 0)
        self.assertEqual(self.out[0], "NOT CHECKED: �� bad")
        self.assertTrue(self.out[-1].endswith("exit=0 lines=3"), self.out)
        out = []
        qa_tick_run.main(["--job", "read_tick", "--state-dir", self.sd], runner=FakeRunner(rc=0, text="NOT CHECKED: a\x1b[31m\ud800"), now=lambda: NOW, out=out.append)
        self.assertEqual(out[0], "NOT CHECKED: a\\x1b[31m\\ud800")
        for line in out:
            line.encode("utf-8")
        # KeyboardInterrupt and SystemExit from the runner propagate, and the lock is freed
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                self.go("reentry_tick", runner=FakeRunner(exc=exc()))
        fd = os.open(self.p("reentry_tick.lock"), os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.close(fd)


class Doc(unittest.TestCase):
    def test_install_doc_names_the_cron_command_the_switch_and_the_stop_file(self):
        text = Path(ROOT, "docs", "qa-tick-install.md").read_text()
        for needle in ("tools/qa_tick.py", "tools/read_tick.py", "tools/reentry_tick.py",           # 1 what each tool does
                       "qa-facts.json", "tools/gh_facts_collect.py", "reentry-queue.json", "reentry-facts.json",   # 2 input files
                       "qa_tick.stop", "qa_tick.lock", "qa_tick.cron.lock", "qa_tick-runs.jsonl", "qa-tick-state.json", "logs/",   # 3 state table
                       "--print-cron",                                                              # 4
                       "~/wo/venv/bin/python",                                                      # 5 tower python
                       "touch STATE/qa_tick.stop",                                                  # 6 stop file
                       "a person types `--apply` after 3 clean dry runs",                           # 7 going live
                       "## NOT CHECKED"):                                                           # 8
            self.assertIn(needle, text)
        nc = text.split("## NOT CHECKED", 1)[1]
        for needle in ("live KV", "crontab", "tower python", "timezone"):
            self.assertIn(needle, nc)


class LiveProofDoc(unittest.TestCase):
    @staticmethod
    def section():
        text = Path(ROOT, "docs", "qa-tick-install.md").read_text()
        assert text.count("## Live proof") == 1 and text.index("## Live proof") < text.index("## Stop")
        return text.split("## Live proof", 1)[1].split("\n## ", 1)[0]

    def test_install_doc_has_a_live_proof_section_with_the_command_and_both_outcomes(self):
        s = self.section()
        for needle in ("python3 dume_store.py get", "QA_PASSED", "QA_FAILED", "stage 4", "stage 2"):
            self.assertIn(needle, s)

    def test_live_proof_section_names_the_kill_switch(self):
        s = self.section()
        self.assertIn("touch STATE/qa_tick.stop", s)
        self.assertIn("rm STATE/qa_tick.stop", [ln.strip() for ln in s.splitlines()])  # the exact line, not a substring of a word


if __name__ == "__main__":
    unittest.main()
