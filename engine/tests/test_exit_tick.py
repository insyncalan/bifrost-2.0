"""Plan row 1926 (G11), part A: tools/exit_tick.py (the caller of exit_driver.drive_exit). Facts, writer and state folder are injected fakes;
nothing real is started: no KV, no Dum-E, no wo.py, no crontab, no real clock."""
import datetime
import io
import json
import os
import signal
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


class ToolHostile(Guard):
    def run_tool(self, tickets=None, facts=None, done=None, extra=(), writer=None):
        signal.alarm(10)                                          # each run gets its own 10 s
        for n, v in (("tickets.json", {"1926": tk()} if tickets is None else tickets), ("facts.json", {"1926": good()} if facts is None else facts), ("done.json", [] if done is None else done)):
            if not os.path.lexists(self.p(n)):
                Path(self.p(n)).write_text(json.dumps(v))
        rc = exit_tick.main(["--tickets", self.p("tickets.json"), "--facts", self.p("facts.json"), "--done", self.p("done.json")] + list(extra), out=self.out.append, writer=writer)
        return rc

    def not_checked(self, rc):
        self.assertEqual(rc, 2, self.out)
        self.assertTrue(any(x.startswith("NOT CHECKED: ") for x in self.out), self.out)
        self.assertTrue(self.out[-1].startswith("exit_tick tickets="), self.out)

    def test_input_files_that_are_not_regular_files(self):
        # --tickets, --facts, --done each as a FIFO, a symlink or a folder: refused, exit 2, NOT CHECKED, the summary line; nothing hangs, nothing is driven
        for name in ("tickets.json", "facts.json", "done.json"):
            for kind in HOSTILE:
                with self.subTest(file=name, kind=kind):
                    self.out.clear()
                    for f in os.listdir(self.sd):
                        fp = self.p(f)
                        (os.rmdir if os.path.isdir(fp) and not os.path.islink(fp) else os.remove)(fp)
                    self.hostile(kind, name)
                    w = Writer()
                    rc = self.run_tool(extra=["--apply"], writer=w)
                    self.not_checked(rc)
                    self.assertEqual(w.items, [])
                    self.assertFalse(any(x.startswith("written:") for x in self.out))
                    self.assertEqual(self.out[-1], exit_tick.NO_COUNTS if name != "facts.json" else "exit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1")

    def test_a_done_file_that_is_not_there_is_empty(self):
        self.assertEqual(self.run_tool(), 0)
        os.remove(self.p("done.json"))
        self.assertEqual(exit_tick.main(["--tickets", self.p("tickets.json"), "--facts", self.p("facts.json"), "--done", self.p("done.json")], out=self.out.append), 0)

    def test_nested_json_is_not_checked_not_a_traceback(self):
        for name in ("tickets.json", "facts.json", "done.json"):
            with self.subTest(file=name):
                self.out.clear()
                self.hostile("deep", name)
                self.not_checked(self.run_tool())
                os.remove(self.p(name))

    def test_bad_utf8_and_oversize_inputs(self):
        for name in ("tickets.json", "facts.json", "done.json"):
            with self.subTest(file=name):
                self.out.clear()
                self.hostile("utf8", name)
                self.not_checked(self.run_tool())
                os.remove(self.p(name))
        self.out.clear()
        with open(self.p("facts.json"), "wb") as f:
            f.truncate(exit_tick.MAX_INPUT + 1)                      # sparse file, 1 byte over the cap
        self.not_checked(self.run_tool())
        self.assertTrue(any("too big" in x for x in self.out), self.out)

    def test_an_unexpected_crash_is_not_checked_not_a_traceback(self):
        with mock.patch.object(exit_tick, "drive", side_effect=RuntimeError("boom")):
            rc = self.run_tool()
        self.not_checked(rc)
        self.assertEqual(self.out[-1], exit_tick.NO_COUNTS)

    def test_the_done_file_write_never_follows_a_symlink_or_blocks(self):
        victim = self.p("victim")
        Path(victim).write_text("keep")
        os.symlink(victim, self.p("done.json.tmp"))                # a planted temp name
        self.assertEqual(self.run_tool(extra=["--apply"], writer=Writer()), 0, self.out)
        self.assertEqual(Path(victim).read_text(), "keep")         # not written through
        self.assertEqual(json.loads(Path(self.p("done.json")).read_text()), [["1926", H1]])
        Path(self.p("done.json")).write_text("[]")
        os.mkfifo(self.p("done.json.tmp"))                         # a FIFO in the temp name must not hang the open
        self.out.clear()
        self.assertEqual(self.run_tool(extra=["--apply"], writer=Writer()), 0, self.out)
        self.assertEqual(json.loads(Path(self.p("done.json")).read_text()), [["1926", H1]])

    def test_one_bad_ticket_does_not_skip_the_others(self):
        # Hawkeye's probes: named_tests [1,[2]], tests_in_change 5, ready_for_qa 'x' / 5 / [1] made the driver raise and the whole run died
        for label, mk in (("named_tests", lambda t: dict(good(t), named_tests=[1, [2]])), ("tests_in_change", lambda t: dict(good(t), tests_in_change=5)),
                          ("rfq str", lambda t: dict(good(t), ready_for_qa="x")), ("rfq int", lambda t: dict(good(t), ready_for_qa=5)), ("rfq list", lambda t: dict(good(t), ready_for_qa=[1]))):
            with self.subTest(label):
                self.out.clear()
                rc = self.run_tool(tickets={"1": tk(), "2": tk()}, facts={"1": mk("1"), "2": good("2")})
                self.assertEqual(rc, 0, self.out)      # row 2365: a NOT CHECKED ticket beside a checked one is skipped
                self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in self.out), self.out)
                self.assertTrue(any("ticket 2 BUILD_EXIT_CHECKED pass" in x for x in self.out), self.out)         # the good ticket still ran
                self.assertEqual(self.out[-1], "exit_tick tickets=2 checked=1 jobs=0 written=0 not_checked=1")
                for f in os.listdir(self.sd):
                    os.remove(self.p(f))

    def test_a_lone_surrogate_or_a_control_char_prints_safely(self):
        for key in ("\ud800x", "a\nexit_tick tickets=9 checked=9 jobs=9 written=9 not_checked=9"):
            with self.subTest(key=key):
                self.out.clear()
                rc = self.run_tool(tickets={key: tk()}, facts={})
                self.assertEqual(rc, 2, self.out)
                for line in self.out:
                    line.encode("utf-8")                                      # every printed line can be written as UTF-8
                    self.assertNotIn("\n", line)
                self.assertEqual(self.out[-1], "exit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1")
                self.assertEqual([x for x in self.out if x.startswith("exit_tick ")], [self.out[-1]])
                for f in os.listdir(self.sd):
                    os.remove(self.p(f))
        buf = io.StringIO()
        enc = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        Path(self.p("tickets.json")).write_text(json.dumps({"\ud800x": tk()}))
        Path(self.p("facts.json")).write_text("{}")
        with mock.patch("sys.stdout", enc):                                 # the real print, to a strict UTF-8 stream
            rc = exit_tick.main(["--tickets", self.p("tickets.json"), "--facts", self.p("facts.json")])
        self.assertEqual(rc, 2)

    def test_a_done_path_that_exists_but_is_not_a_regular_file_is_not_checked(self):
        # only a MISSING path is empty; a folder, a FIFO, a dangling symlink and /dev/null are NOT CHECKED, exit 2, nothing driven or written
        def mk_dir(p): os.mkdir(p)
        def mk_fifo(p): os.mkfifo(p)
        def mk_dangling(p): os.symlink(self.p("nowhere"), p)
        for label, make, path in (("dir", mk_dir, None), ("fifo", mk_fifo, None), ("dangling", mk_dangling, None), ("devnull", None, "/dev/null")):
            with self.subTest(label):
                self.out.clear()
                for f in os.listdir(self.sd):
                    fp = self.p(f)
                    (os.rmdir if os.path.isdir(fp) and not os.path.islink(fp) else os.remove)(fp)
                Path(self.p("tickets.json")).write_text(json.dumps({"1926": tk()}))
                Path(self.p("facts.json")).write_text(json.dumps({"1926": good()}))
                done = path or self.p("done.json")
                if make:
                    make(done)
                w = Writer()
                for extra in ([], ["--apply"]):
                    self.out.clear()
                    rc = exit_tick.main(["--tickets", self.p("tickets.json"), "--facts", self.p("facts.json"), "--done", done] + extra, out=self.out.append, writer=w)
                    self.assertEqual(rc, 2, self.out)
                    self.assertTrue(any(x.startswith("NOT CHECKED: tickets or done file not read") for x in self.out), self.out)
                    self.assertEqual(self.out[-1], exit_tick.NO_COUNTS)
                self.assertEqual(w.items, [])                                     # no double write

    def test_a_state_dir_that_is_read_only_is_not_checked(self):
        self.run_tool()                                            # makes the three files
        real_open = os.open

        def read_only_dir(path, *a, **k):                          # the same refusal a chmod 555 folder gives, also to root
            if str(path).endswith(".tmp"):
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, *a, **k)
        with mock.patch("os.open", side_effect=read_only_dir):
            rc = self.run_tool(extra=["--apply"], writer=Writer())
        self.assertEqual(rc, 2, self.out)
        self.assertTrue(any(x.startswith("NOT CHECKED: done file not written") for x in self.out), self.out)
        self.assertTrue(self.out[-1].startswith("exit_tick tickets=1"))


if __name__ == "__main__":
    unittest.main()

    def test_every_ticket_not_checked_is_exit_2(self):
        # row 2365: nothing checkable = exit 2 (one NOT CHECKED ticket beside a checked one is exit 0, see the test above)
        self.out.clear()
        rc = self.run_tool(tickets={"1": tk(), "2": tk()}, facts={"1": dict(good("1"), tests_in_change=5), "2": dict(good("2"), tests_in_change=5)})
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(self.out[-1], "exit_tick tickets=2 checked=0 jobs=0 written=0 not_checked=2")
