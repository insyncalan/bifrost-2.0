"""Plan row 1926 (G11): tools/exit_tick.py (the caller of exit_driver.drive_exit) and tools/exit_tick_run.py (its scheduled wrapper). Facts, writer, runner, clock and state folder are injected fakes;
nothing real is started: no tool process, no KV, no Dum-E, no wo.py, no crontab, no real clock."""
import datetime
import fcntl
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import db, exit_driver  # noqa: E402
import exit_tick  # noqa: E402
import exit_tick_run  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 2, 9, 14, tzinfo=DUBAI)
H1, H2 = "a" * 40, "b" * 40
SIG = {"head": H1, "pr": 7, "ticket": "1926", "actor": "x", "time": "t"}


def good(ticket="1926", head=H1):
    """exit_check facts that pass"""
    named = ["engine/tests/test_x.py::A::test_1"]
    return {"ticket": ticket, "head": head, "ready_for_qa": {"head": head, "pr": 7, "ticket": ticket, "actor": "x", "time": "t"}, "named_tests": named,
            "tests_in_change": named, "tests_changed": named, "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": "clean"}}


def bad(ticket="1926", head=H1):
    return dict(good(ticket, head), scan={"head": head, "result": "dirty"})


def tk(stage=2, signal=SIG, builder="Parker"):
    return {"stage": stage, "ready_for_qa": signal, "builder": builder}


class Spy:
    """facts_of that counts its calls"""
    def __init__(self, facts):
        self.facts, self.calls = facts, []

    def __call__(self, t):
        self.calls.append(t)
        return self.facts.get(t)


class Writer:
    def __init__(self, exc=None):
        self.items, self.exc = [], exc

    def __call__(self, item):
        if self.exc:
            raise self.exc
        self.items.append(item)


class Drive(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []

    def p(self, n):
        return os.path.join(self.sd, n)

    def files(self, tickets, facts, done=None):
        Path(self.p("tickets.json")).write_text(json.dumps(tickets))
        Path(self.p("facts.json")).write_text(json.dumps(facts))
        if done is not None:
            Path(self.p("done.json")).write_text(json.dumps(done))
        return ["--tickets", self.p("tickets.json"), "--facts", self.p("facts.json"), "--done", self.p("done.json")]

    def main(self, args, writer=None):
        return exit_tick.main(args, out=self.out.append, writer=writer)

    def summary(self):
        return [x for x in self.out if x.startswith("exit_tick ")][-1]

    def test_only_stage_2_with_a_signal_is_driven(self):
        tickets = {"1": tk(stage=1), "3": tk(stage=3), "4": tk(signal=None), "5": tk(signal={}), "6": "junk", "2": tk()}
        spy = Spy({"2": good("2")})
        rep = exit_tick.drive(tickets, spy)
        self.assertEqual(spy.calls, ["2"])                    # only the stage 2 ticket with a signal
        self.assertEqual([e["ticket"] for e in rep["events"]], ["2"])
        self.assertEqual(rep["tickets"], 1)
        spy = Spy({t: good(t) for t in tickets})
        rep = exit_tick.drive({k: v for k, v in tickets.items() if k != "2"}, spy)
        self.assertEqual((spy.calls, rep["events"], rep["tickets"]), ([], [], 0))

    def test_dry_writes_nothing(self):
        w = Writer()
        args = self.files({"1926": tk()}, {"1926": good()}, done=[])
        self.assertEqual(self.main(args, writer=w), 0)          # a writer is there but no --apply
        self.assertEqual((w.items, os.path.getsize(self.p("done.json"))), ([], len("[]")))
        self.assertEqual(json.loads(Path(self.p("done.json")).read_text()), [])
        rep = exit_tick.drive({"1926": tk()}, Spy({"1926": good()}))
        self.assertIs(rep["shadow"], True)
        self.assertEqual((rep["writes"], len(rep["events"]), len(rep["checked"])), (0, 1, 1))
        self.assertIn("exit_tick tickets=1 checked=1 jobs=0 written=0 not_checked=0", self.out)

    def test_missing_facts_are_not_checked(self):
        for facts in ({}, {"1926": dict(good(), head="abc")}, {"1926": dict(good(), head="A" * 40)}, {"1926": None}, {"1926": "x"}):
            self.out.clear()
            self.assertEqual(self.main(self.files({"1926": tk()}, facts, done=[])), 2, facts)
            rep = exit_tick.drive({"1926": tk()}, lambda t: facts.get(t))
            self.assertEqual([x["ticket"] for x in rep["not_checked"]], ["1926"])
            self.assertEqual((rep["events"], rep["checked"]), ([], []))
            self.assertIn("exit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1", self.out)
        self.out.clear()                                       # a facts file that is not there is NOT CHECKED too
        os.remove(self.p("facts.json"))
        self.assertEqual(self.main(["--tickets", self.p("tickets.json"), "--facts", self.p("facts.json"), "--done", self.p("done.json")]), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ") for x in self.out))

    def test_a_fail_gives_one_job(self):
        rep = exit_tick.drive({"1926": tk()}, Spy({"1926": bad()}))
        self.assertEqual(len(rep["jobs"]), 1)
        self.assertEqual((rep["jobs"][0]["kind"], rep["jobs"][0]["lead"], rep["jobs"][0]["ticket"]), ("exit_check_failed", "Parker", "1926"))
        self.assertEqual(rep["not_checked"], [])
        # the injected writer records the job as ONE outbox row per ticket and head; a rerun adds none; wo.py is never called
        con = db.migrate(db.connect())
        w = exit_tick.outbox_job_writer(con, 5000)
        with mock.patch("subprocess.run") as sub, mock.patch("subprocess.Popen") as pop, mock.patch("os.system") as osys:
            rep = exit_tick.drive({"1926": tk()}, Spy({"1926": bad()}), apply=True, writer=w)
        calls = sub.mock_calls + pop.mock_calls + osys.mock_calls                                  # nothing is sent: no wo.py, no process at all
        w({"ticket": "1926", "event": rep["events"][0]["event"], "job": rep["jobs"][0]})            # the same ticket and head again
        rows = con.execute("SELECT ticket, kind, idem_key FROM outbox").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("1926", exit_tick.JOB_KIND, "%s:1926:%s" % (exit_tick.JOB_KIND, H1[:8]))])
        self.assertEqual((rep["writes"], calls), (1, []))
        rep2 = exit_tick.drive({"1926": tk(), "7": tk()}, Spy({"1926": bad(), "7": bad("7", H2)}), apply=True, writer=w)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 2)             # a second ticket, a second row; the first is not doubled
        self.assertEqual(rep2["writes"], 2)
        # a pass writes no job row
        con2 = db.migrate(db.connect())
        exit_tick.drive({"1926": tk()}, Spy({"1926": good()}), apply=True, writer=exit_tick.outbox_job_writer(con2, 5000))
        self.assertEqual(con2.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)
        # no builder: 0 jobs and NOT CHECKED 'no builder named' (the driver still builds the BUILD_EXIT_CHECKED event for that ticket: read at exit_driver.py:49-51, so 1 event here, not 0)
        for builder in (None, "", "  "):
            rep = exit_tick.drive({"1926": tk(builder=builder)}, Spy({"1926": bad()}))
            self.assertEqual(rep["jobs"], [])
            self.assertEqual(len(rep["not_checked"]), 1)
            self.assertIn("no builder named", rep["not_checked"][0]["why"])
            self.assertEqual(len(rep["events"]), 1)
        self.assertEqual(self.main(self.files({"1926": tk(builder=None)}, {"1926": bad()}, done=[])), 2)

    def test_done_heads_and_failed_writes(self):
        w = Writer()
        spy = Spy({"1926": good()})
        rep = exit_tick.drive({"1926": tk()}, spy, apply=True, writer=w, done={("1926", H1)})
        self.assertEqual((rep["events"], rep["checked"], w.items), ([], [], []))               # skipped: checked already
        rep = exit_tick.drive({"1926": tk()}, Spy({"1926": good("1926", H2)}), apply=True, writer=w, done={("1926", H1)})
        self.assertEqual(rep["checked"], [("1926", H2)])                                       # a new head is taken
        # the done file: a dry run adds 0 pairs, a live run adds the written pair
        args = self.files({"1926": tk()}, {"1926": good()}, done=[])
        self.assertEqual(self.main(args), 0)
        self.assertEqual(json.loads(Path(self.p("done.json")).read_text()), [])
        w = Writer()
        self.assertEqual(self.main(args + ["--apply"], writer=w), 0)
        self.assertEqual(json.loads(Path(self.p("done.json")).read_text()), [["1926", H1]])
        self.assertEqual(len(w.items), 1)
        self.out.clear()
        self.assertEqual(self.main(args + ["--apply"], writer=w), 0)                             # the head is done: nothing again
        self.assertEqual(len(w.items), 1)
        self.assertIn("exit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=0", self.out)
        # a writer that raises: listed not_checked, pair not added, the next run takes the head again
        Path(self.p("done.json")).write_text("[]")
        self.out.clear()
        self.assertEqual(self.main(args + ["--apply"], writer=Writer(exc=RuntimeError("down"))), 2)
        self.assertEqual(json.loads(Path(self.p("done.json")).read_text()), [])
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1926") for x in self.out))
        self.assertIn("exit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1", self.out)
        w = Writer()
        self.assertEqual(self.main(args + ["--apply"], writer=w), 0)
        self.assertEqual((len(w.items), json.loads(Path(self.p("done.json")).read_text())), (1, [["1926", H1]]))
        # a done file that cannot be read: NOT CHECKED, nothing driven, nothing written
        Path(self.p("done.json")).write_text("{not json")
        w = Writer()
        self.out.clear()
        self.assertEqual(self.main(args + ["--apply"], writer=w), 2)
        self.assertEqual(w.items, [])

    def test_apply_is_not_wired_yet(self):
        args = self.files({"1926": tk(), "7": tk()}, {"1926": bad(), "7": good("7")}, done=[])
        before = {n: Path(self.p(n)).read_bytes() for n in os.listdir(self.sd)}
        rc = self.main(args + ["--apply"])                                                       # the tool as shipped: no writer
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named", self.out)
        self.assertEqual({n: Path(self.p(n)).read_bytes() for n in os.listdir(self.sd)}, before)   # 0 events, 0 jobs, no file written
        self.assertIn("exit_tick tickets=- checked=- jobs=- written=- not_checked=-", self.out)
        self.assertIsNone(exit_tick.WRITER)                                                      # nothing is wired as shipped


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
        D = {"ts": "x", "mode": "dry", "rc": 0, "summary": "s"}
        refused = "REFUSED: --apply needs 3 clean dry runs in a row"
        # 4 refused cases: empty log, 2 clean, a middle rc 1, the last an apply run
        for seed in ([], [D, D], [D, dict(D, rc=1), D], [D, D, dict(D, mode="apply")]):
            self.out.clear()
            self.seed(seed)
            rc, r = self.go(["--apply"])
            self.assertEqual((rc, r.calls), (2, []), seed)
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

    def test_the_wrapper_never_starts_the_real_tool(self):
        cmd = exit_tick_run.build_command("python3", False, "S", "S/t.json", "S/f.json")
        self.assertEqual(cmd[:2], ["python3", exit_tick_run.TOOL])
        self.assertEqual(exit_tick_run.build_command("python3", True, "S", "S/t.json", "S/f.json")[-1], "--apply")


class Cron(unittest.TestCase):
    def test_the_printed_line_is_never_live(self):
        out = []
        for extra in ([], ["--python", "/usr/bin/python3", "--checkout", "/srv/b", "--logs-dir", "/srv/l"]):
            out.clear()
            before = set(os.listdir(tempfile.gettempdir()))
            rc = exit_tick_run.main(["--print-cron", "--state-dir", "/nonexistent-state"] + extra, out=out.append)
            self.assertEqual(rc, 0)
            self.assertEqual(len(out), 2)
            self.assertTrue(out[0].startswith("# once, by hand"))
            self.assertIn("flock -n", out[1])
            self.assertIn("exit_tick_run.py", out[1])
            self.assertEqual("\n".join(out).count("--apply"), 0)                                 # never live
            self.assertEqual(set(os.listdir(tempfile.gettempdir())), before)                     # installs and writes nothing
        self.assertFalse(os.path.exists("/nonexistent-state"))
        out.clear()
        self.assertEqual(exit_tick_run.main(["--print-cron", "--apply", "--state-dir", "/x"], out=out.append), 2)   # --print-cron never takes --apply
        self.assertEqual(out, ["REFUSED: --print-cron never takes --apply"])


if __name__ == "__main__":
    unittest.main()
