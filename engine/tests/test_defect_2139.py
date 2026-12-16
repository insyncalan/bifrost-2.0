"""Defect 2139 part 1: tools/exit_facts_run.py, the scheduled producer of DIR/exit-facts.json (gh_facts_collect, then exit_facts --write).
Fixtures only: temp folders, an injected runner, stubbed readers. No ~/wo/state, no network, no KV, no Dum-E."""
import contextlib
import fcntl
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402
import gh_facts_collect  # noqa: E402

BIFROST = "insyncalan/bifrost-2.0"
H = "a" * 40
BODY = "Row 2139\nDoD-1 | the producer | engine/tests/test_defect_2139.py::Producer::test_a"
SIG = {"head": H, "pr": 7, "ticket": "2139", "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00"}


def gh(ticket="2139"):
    return {ticket: {"ticket": ticket, "pr": 7, "head_sha": H, "head8": H[:8], "read_at": "2026-12-06T21:00:00+04:00", "repo": BIFROST,
                     "approvals": {"pr": 7, "sha": H, "tests": "pass", "scan": "pass", "read_approve_head": "not checked"}}}


class Fake:
    """the injected runner: the collector call writes the facts files it is told to, the exit_facts call runs the real exit_facts.main on stubbed readers"""

    def __init__(self, facts=None):
        self.facts, self.calls = facts or {}, []

    def __call__(self, argv, timeout, env):
        self.calls.append(argv)
        tool = os.path.basename(argv[1])
        if tool == "gh_facts_collect.py":
            d = argv[argv.index("--out-dir") + 1]
            stub = type("Stub", (), {"open_prs": lambda self: {"status": "done", "detail": {"prs": [], "count": 0, "complete": True, "result_rows_cut": False}}})()
            crc = gh_facts_collect.main(argv[2:], client=stub, rows=lambda: {}, out=lambda l: None)      # the REAL flag parser: a drifting flag is rc 2 here, so the tests go red
            if crc != 0:
                return crc, "collector flags refused"
            if "--write" in argv:
                for t, f in self.facts.items():
                    with open(os.path.join(d, "%s-%s.json" % (t, H[:8])), "w") as fh:
                        json.dump({t: f}, fh)
            return 0, "collected"
        lines = []
        rc = exit_facts.main(argv[2:], out=lines.append, tickets_reader=lambda r, d: ({"2139": {"ready_for_qa": SIG}}, []), changed_reader=lambda head: ["tests/test_defect_2139.py::test_a"])
        return rc, "\n".join(lines)


class Producer(unittest.TestCase):
    def load(self, name):
        with open(os.path.join(self.d, name)) as fh:
            return json.load(fh)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.bodies = os.path.join(self.d, "bodies.json")
        with open(self.bodies, "w") as fh:
            json.dump({"2139": BODY}, fh)

    def args(self, *extra):
        return ["--state-dir", self.d, "--runlog", os.path.join(self.d, "runlog.jsonl"), "--kv", "--bodies", self.bodies, *extra]

    def go(self, fake, *extra):
        lines = []
        rc = exit_facts_run.main(self.args(*extra), run=fake, out=lines.append)
        return rc, lines

    def test_the_producer_writes_exit_facts_json(self):      # AP1: ONE file (exit_facts writes one, not two)
        fake = Fake(gh())
        rc, lines = self.go(fake, "--apply")
        path = os.path.join(self.d, "exit-facts.json")
        self.assertTrue(os.path.isfile(path), lines)
        self.assertEqual(rc, 0, lines)
        with open(path) as fh:
            got = json.load(fh)
        self.assertEqual((sorted(got), got["2139"]["head"], got["2139"]["pre_ci"]), (["2139"], H, {"head": H, "result": "pass"}))
        self.assertIn(BIFROST, fake.calls[0])      # collector first, for bifrost-2.0
        self.assertEqual(os.path.basename(fake.calls[1][1]), "exit_facts.py")

    def test_dry_by_default_writes_no_facts_file(self):
        fake = Fake(gh())
        rc, lines = self.go(fake)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))
        self.assertTrue(all("--write" not in c for c in fake.calls))

    def test_missing_facts_are_not_checked(self):      # AP5
        fake = Fake({})
        rc, lines = self.go(fake, "--apply")
        text = "\n".join(lines)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: 2139: no gh facts file of this ticket", text)
        self.assertEqual(self.load("exit-facts.json"), {})      # no entry: the exit tick cannot move the row

    def test_a_held_lock_or_stop_file_runs_nothing(self):
        open(os.path.join(self.d, "exit-facts.stop"), "w").close()
        fake = Fake(gh())
        rc, lines = self.go(fake, "--apply")
        self.assertEqual((rc, fake.calls), (0, []))

    def test_a_held_lock_is_one_line_exit_0_and_runs_nothing(self):
        with open(os.path.join(self.d, "exit-facts-run.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fake = Fake(gh())
            rc, lines = self.go(fake, "--apply")
        self.assertEqual((rc, fake.calls), (0, []))
        self.assertEqual(len(lines), 1)
        self.assertIn("holds the lock", lines[0])

    def test_collector_exit_1_still_runs_exit_facts_with_one_not_checked_line(self):
        class One(Fake):
            def __call__(self, argv, timeout, env):
                rc, text = Fake.__call__(self, argv, timeout, env)
                return (1, "pr 9 refused") if os.path.basename(argv[1]) == "gh_facts_collect.py" else (rc, text)
        fake = One(gh())
        rc, lines = self.go(fake, "--apply")
        text = "\n".join(lines)
        self.assertEqual([os.path.basename(c[1]) for c in fake.calls], ["gh_facts_collect.py", "exit_facts.py"])
        self.assertEqual(sum(1 for l in lines if l.startswith("NOT CHECKED: exit facts run: collector exit 1")), 1, text)
        self.assertIn("stale", text)

    def test_a_collector_timeout_is_not_checked_exit_2_exit_facts_not_run(self):
        calls = []

        def slow(argv, timeout, env):
            calls.append(argv)
            raise subprocess.TimeoutExpired(argv, timeout)
        rc, lines = self.go(slow, "--apply")
        self.assertEqual((rc, len(calls)), (2, 1))
        self.assertTrue(any("NOT CHECKED" in l and "timeout after 600 s" in l for l in lines), lines)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))

    def test_first_dry_run_exits_2_gh_dir_missing_and_makes_the_lock_file(self):
        rc, lines = self.go(Fake(gh()))
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines), lines)
        self.assertTrue(os.path.exists(os.path.join(self.d, "exit-facts-run.lock")))      # made even when dry
        self.assertFalse(os.path.exists(os.path.join(self.d, "gh-facts")))

    def test_real_run_closes_stdin(self):
        rc, text = exit_facts_run.real_run([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"], 20, dict(os.environ))
        self.assertEqual((rc, text.strip()), (0, "''"))

    def test_a_collector_that_raises_is_not_checked(self):
        def boom(argv, timeout, env):
            raise OSError("x")
        rc, lines = self.go(boom, "--apply")
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED") for l in lines))


class Bodies(unittest.TestCase):
    """part 1, bodies step: DIR/exit-bodies.json is made from an injected read_body(ticket) unless --bodies FILE is given"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.read = []

    def load(self, name):
        with open(os.path.join(self.d, name)) as fh:
            d = json.load(fh)
        return d["bodies"] if name == "exit-bodies.json" else d      # row 2208: the bodies file is {"version", "written", "bodies"}

    def reader(self, bodies):
        def read_body(t):
            self.read.append(t)
            if t not in bodies:
                raise OSError("no such ticket")
            return bodies[t]
        return read_body

    def go(self, fake, read_body, *extra):
        lines = []
        argv = ["--state-dir", self.d, "--runlog", os.path.join(self.d, "runlog.jsonl"), "--kv", *extra]
        rc = exit_facts_run.main(argv, run=fake, out=lines.append, read_body=read_body)
        return rc, lines

    def test_bodies_file_is_written_from_the_injected_reader(self):
        rc, lines = self.go(Fake(gh()), self.reader({"2139": BODY}), "--apply")
        self.assertEqual(self.load("exit-bodies.json"), {"2139": BODY})
        self.assertEqual((rc, self.read), (0, ["2139"]), lines)
        self.assertEqual(self.load("exit-facts.json")["2139"]["head"], H)

    def test_a_body_that_cannot_be_read_is_not_checked_and_left_out(self):
        rc, lines = self.go(Fake(gh()), self.reader({}), "--apply")
        text = "\n".join(lines)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: 2139: ticket body not read (OSError)", text)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))      # row 2284: no body read, no file written
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))      # row 2284: exit_facts not run

    def test_bodies_file_given_means_no_read_and_nothing_written(self):
        given = os.path.join(self.d, "mine.json")
        with open(given, "w") as fh:
            json.dump({"2139": BODY}, fh)
        rc, lines = self.go(Fake(gh()), self.reader({"2139": "other"}), "--apply", "--bodies", given)
        self.assertEqual((rc, self.read), (0, []), lines)
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))
        self.assertEqual(self.load("mine.json"), {"2139": BODY})

    def test_dry_writes_no_bodies_file(self):
        self.go(Fake(gh()), self.reader({"2139": BODY}))
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-bodies.json")))

    def test_no_reader_default_is_not_checked_exit_2(self):
        lines = []
        os.makedirs(os.path.join(self.d, "wo"))
        argv = ["--state-dir", self.d, "--runlog", "r", "--kv", "--apply", "--wo-dir", os.path.join(self.d, "wo")]
        rc = exit_facts_run.main(argv, run=Fake(gh()), out=lines.append)      # no dume_store.py in the fixture wo dir
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: no ticket reader", "\n".join(lines))
        self.assertFalse(os.path.exists(os.path.join(self.d, "exit-facts.json")))


class RunlogContract(unittest.TestCase):
    def test_a_line_shaped_like_feed_counters_is_accepted(self):      # engine/bifrost/feed.py:129 trigger_log keys
        import exit_tick
        line = {"events": 1, "trigger": {"READY_FOR_QA": 1}, "trigger_log": [
            {"name": "READY_FOR_QA", "ticket": "2139", "head_sha": H, "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00", "evidence": "https://github.com/%s/pull/7" % BIFROST, "event_id": "github:pr:7:ready:%s:2026-12-06" % H}]}
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "runlog.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps(line) + "\n")
            got = exit_tick._runlog_events(p)
            sig, why = exit_tick._signal_of(got["2139"], "2139")
        self.assertEqual(sig, {"head": H, "pr": 7, "ticket": "2139", "actor": "builder-login", "time": "2026-12-06T21:00:00+04:00"}, why)


# ---- part 2 (AP2, AP3, AP4): the exit tick on the ticks-main state, dry first, --apply only by hand ----
import exit_tick  # noqa: E402
import exit_tick_run  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from tests import test_g11_v1_n1a_exit_kv as n1a  # noqa: E402  (FakeKV, facts, trig, Base: the KV double the exit tick tests use)

OLD_STATE = "/home/x/wo/state/bifrost-ticks"
MAIN_STATE = "/home/x/wo/state/bifrost-ticks-main"
VENV = "/home/x/venv/bin/python"
DOC = os.path.join(ROOT, "docs", "exit-tick-install.md")


class ExitTickState(unittest.TestCase):
    def cron(self, state):
        lines = []
        rc = exit_tick_run.main(["--print-cron", "--state-dir", state, "--python", VENV, "--checkout", "/home/x/bifrost-ticks-main",
                                 "--kv", "--runlog", state + "/feed-runlog.jsonl"], out=lines.append)
        return rc, lines

    def test_exit_tick_reads_ticks_main_state(self):      # AP2: 1 state folder, 0 reads of the old one
        rc, lines = self.cron(MAIN_STATE)
        self.assertEqual(rc, 0, lines)
        line = lines[1]
        self.assertIn("%s /home/x/bifrost-ticks-main/tools/exit_tick_run.py --state-dir %s --kv --runlog %s/feed-runlog.jsonl" % (VENV, MAIN_STATE, MAIN_STATE), line)
        self.assertNotIn(OLD_STATE + "/", line.replace(MAIN_STATE, "MAIN"))
        self.assertNotIn("/usr/bin/python3", line)
        self.assertNotIn("--apply", line)
        # the command the wrapper really runs: every path under the one state folder, 0 under the old one, dry
        with tempfile.TemporaryDirectory() as tmp:
            sd = os.path.join(tmp, "bifrost-ticks-main")
            os.mkdir(sd)
            seen = []
            outl = []
            exit_tick_run.main(["--state-dir", sd, "--kv", "--runlog", os.path.join(sd, "feed-runlog.jsonl")], runner=lambda cmd: (seen.append(cmd) or (0, "exit_tick tickets=0 checked=0 jobs=0 written=0 not_checked=0")), out=outl.append)
            self.assertEqual(len(seen), 1, outl)
            cmd = seen[0]
            for flag in ("--kv", "--runlog"):
                self.assertIn(flag, cmd)
            self.assertNotIn("--apply", cmd)
            for flag in ("--runlog", "--facts", "--done", "--outbox"):
                self.assertEqual(os.path.dirname(cmd[cmd.index(flag) + 1]), sd, cmd)

    def test_the_install_doc_shows_the_ticks_main_kv_line(self):      # AP2: the doc carries the line the flag prints, dry, no --apply
        rc, lines = self.cron(MAIN_STATE)
        with open(DOC) as fh:
            doc = fh.read()
        self.assertTrue(lines[1] in doc, "docs/exit-tick-install.md lacks the ticks-main --kv --runlog line: " + lines[1])


class ExitTickKv(n1a.Base):
    def run_main(self, kv, args, opened=None):      # row 2361: --kv --apply opens with stage_sender and loads the tower client: fake both
        import ready_fix_tick
        def opener(by, wo_dir=None, stage_sender=None):      # row 2361: accept stage_sender
            if opened is not None:
                opened.append(by)
            return kv
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", opener), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *x, **y: {"status": "done"})), contextlib.redirect_stderr(err):
            rc = exit_tick.main(args, out=self.out.append)
        self.err = err.getvalue()
        return rc

    def two_rows(self):
        kv = n1a.FakeKV({"1990": dict(n1a.NEW2), "1991": dict(n1a.NEW2, gh_state={"head_sha": n1a.H2}), "1992": {"stage": 3, "stage_numbering": 2}})
        log = self.runlog(n1a.trig("1990", n1a.H1, 7), n1a.trig("1991", n1a.H2, 8), n1a.trig("1992", n1a.H1, 9))
        fp = self.wj("facts.json", {"1990": n1a.facts("1990", n1a.H1), "1991": n1a.facts("1991", n1a.H2, pr=8), "1992": n1a.facts("1992", n1a.H1, pr=9)})
        return kv, log, fp

    def test_dry_run_checks_stage_2_rows_and_writes_nothing(self):      # AP3: every such row checked, 0 writes
        kv, log, fp = self.two_rows()
        before = json.dumps(kv.r, sort_keys=True)
        rc = self.run_main(kv, ["--kv", "--runlog", log, "--facts", fp, "--outbox", self.p("o.db"), "--done", self.p("done.json")])
        self.assertEqual(rc, 0, self.out)
        self.assertIn("exit_tick tickets=2 checked=2 jobs=0 written=0 not_checked=0", self.out)
        self.assertEqual(sorted(x.split()[3] for x in self.out if x.startswith("would write:")), ["1990", "1991"], self.out)
        self.assertTrue(all(c["apply"] is not True for c in kv.calls), kv.calls)
        self.assertEqual(json.dumps(kv.r, sort_keys=True), before)
        self.assertFalse(os.path.exists(self.p("o.db")))
        self.assertFalse(os.path.exists(self.p("done.json")))

    def test_apply_moves_a_passing_row_to_stage_3(self):      # AP4: 1 row 2 to 3, 1 write, guarded by the revision
        kv, log, fp = self.setup_one()
        rc = self.run_main(kv, self.apply_args(log, fp))
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(len(kv.calls), 1)
        self.assertEqual((kv.calls[0]["step"], kv.calls[0]["apply"], kv.calls[0]["if_rev"]), ("3", True, 1))
        self.assertEqual(kv.r["1990"]["stage"], 3)
        self.assertIn("exit_tick tickets=1 checked=1 jobs=0 written=1 not_checked=0", self.out)

    def test_exit_tick_missing_facts_row_is_not_checked_and_not_moved(self):      # AP4 follow-up: no facts entry for the PR = NOT CHECKED, 0 moves, 0 writes, rc 2, even with --apply
        kv = n1a.FakeKV({"1990": dict(n1a.NEW2)})
        log = self.runlog(n1a.trig("1990", n1a.H1, 7))
        fp = self.wj("facts.json", {})
        before = json.dumps(kv.r, sort_keys=True)
        rc = self.run_main(kv, self.apply_args(log, fp))
        self.assertEqual(rc, 2, self.out)
        self.assertTrue(any("NOT CHECKED" in x and "1990" in x for x in self.out), self.out)
        self.assertEqual([c for c in kv.calls if c.get("apply") is True], [], kv.calls)
        self.assertEqual(len(kv.calls), 0, kv.calls)
        self.assertEqual(kv.r["1990"]["stage"], 2)
        self.assertEqual(json.dumps(kv.r, sort_keys=True), before)
        self.assertEqual(self.jobs(), [])      # the outbox may be opened, it holds 0 jobs
        self.assertIsNone(self.done())

    def test_the_wrapper_defaults_to_dry_and_refuses_apply_before_3_clean_dry_runs(self):      # AP4: --apply stays Jarvis's word
        with tempfile.TemporaryDirectory() as sd:
            ran, outl = [], []
            args = ["--state-dir", sd, "--kv", "--runlog", os.path.join(sd, "r.jsonl")]
            rc = exit_tick_run.main(args + ["--apply"], runner=lambda cmd: ran.append(cmd) or (0, ""), out=outl.append)
            self.assertEqual(rc, 2, outl)
            self.assertEqual(len(ran), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", ran[0])
            self.assertIn("REFUSED: --apply needs 3 clean dry runs in a row", outl)
            ran.clear()
            exit_tick_run.main(args, runner=lambda cmd: ran.append(cmd) or (0, "exit_tick tickets=0 checked=0 jobs=0 written=0 not_checked=0"), out=outl.append)
            self.assertNotIn("--apply", ran[0])


if __name__ == "__main__":
    unittest.main()
