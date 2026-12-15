"""Row NEW-N1b (G11): tools/exit_tick_run.py passes --runlog, --kv, --db and --outbox to exit_tick. Runner, clock and state folder are injected fakes;
nothing real is started: no tool process, no KV, no GitHub, no wo.py, no crontab, no real clock."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = Path(HERE).resolve().parent.parent
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import exit_tick_run  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 3, 9, 14, tzinfo=DUBAI)

def fresh_inputs(sd):
    p = os.path.join(sd, "exit-facts.json")
    Path(p).write_text('{"1": 1}')
    os.utime(p, (NOW.timestamp(), NOW.timestamp()))


OK = "exit_tick tickets=2 checked=1 jobs=1 written=0 not_checked=0"


class FakeRunner:
    def __init__(self, rc=0, text=OK, exc=None):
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
        self.sd = os.path.realpath(d.name)
        self.out = []

    def p(self, n):
        return os.path.join(self.sd, n)

    def go(self, args, runner=None):
        runner = runner or FakeRunner()
        rc = exit_tick_run.main(["--state-dir", self.sd] + args, runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, runner

    def logfile(self):
        f = self.p("exit-tick-runs.jsonl")
        return [json.loads(x) for x in Path(f).read_text().splitlines()] if os.path.isfile(f) else []

    def seed(self, n, mode="dry", rc=0):
        Path(self.p("exit-tick-runs.jsonl")).write_text("".join(json.dumps({"ts": "2026-12-03 09:14", "mode": mode, "rc": rc, "summary": "s"}) + "\n" for _ in range(n)))


class Command(Base):
    def test_kv_and_db_commands_carry_the_new_flags(self):
        py, tool = "python3", exit_tick_run.TOOL
        done, facts = self.p("exit-done.json"), self.p("exit-facts.json")
        kv = [py, tool, "--kv", "--runlog", "/r/feed.jsonl", "--facts", facts, "--done", done, "--outbox", "/o/ob.db"]
        db = [py, tool, "--runlog", "/r/feed.jsonl", "--db", "/b/led.db", "--facts", facts, "--done", done]
        self.assertEqual(exit_tick_run.build_command(py, False, self.sd, "T", facts, runlog="/r/feed.jsonl", kv=True, outbox="/o/ob.db"), kv)
        self.assertEqual(exit_tick_run.build_command(py, True, self.sd, "T", facts, runlog="/r/feed.jsonl", kv=True, outbox="/o/ob.db"), kv + ["--apply"])
        self.assertEqual(exit_tick_run.build_command(py, False, self.sd, "T", facts, runlog="/r/feed.jsonl", db="/b/led.db"), db)
        self.assertEqual(exit_tick_run.build_command(py, True, self.sd, "T", facts, runlog="/r/feed.jsonl", db="/b/led.db"), db + ["--apply"])
        self.assertNotIn("--tickets", kv + db)
        # through main: relative paths are made absolute, the runner gets the same list
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.sd)
        rc, r = self.go(["--kv", "--runlog", "feed.jsonl", "--outbox", "ob.db"])
        self.assertEqual(rc, 0, self.out)
        c = r.calls[0]
        self.assertEqual(c[c.index("--runlog") + 1], os.path.join(self.sd, "feed.jsonl"))
        self.assertEqual(c[c.index("--outbox") + 1], os.path.join(self.sd, "ob.db"))
        self.assertIn("--kv", c)
        self.assertNotIn("--apply", c)
        rc, r = self.go(["--db", "led.db", "--runlog", "feed.jsonl"])
        self.assertEqual(rc, 0, self.out)
        c = r.calls[0]
        self.assertEqual(c[c.index("--db") + 1], os.path.join(self.sd, "led.db"))
        self.assertNotIn("--kv", c)
        self.assertNotIn("--outbox", c)
        self.assertNotIn("--tickets", c)

    def test_old_command_is_unchanged(self):
        old = ["python3", exit_tick_run.TOOL, "--tickets", "S/t.json", "--facts", "S/f.json", "--done", os.path.join("S", "exit-done.json")]
        self.assertEqual(exit_tick_run.build_command("python3", False, "S", "S/t.json", "S/f.json"), old)
        self.assertEqual(exit_tick_run.build_command("python3", True, "S", "S/t.json", "S/f.json"), old + ["--apply"])
        rc, r = self.go([])
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(r.calls[0], [r.calls[0][0], exit_tick_run.TOOL, "--tickets", self.p("exit-tickets.json"), "--facts", self.p("exit-facts.json"), "--done", self.p("exit-done.json")])
        for f in ("--runlog", "--kv", "--db", "--outbox"):
            self.assertNotIn(f, r.calls[0])

    def test_default_outbox_is_in_the_state_dir(self):
        rc, r = self.go(["--kv", "--runlog", "/r/feed.jsonl"])
        self.assertEqual(rc, 0, self.out)
        c = r.calls[0]
        self.assertEqual(c[c.index("--outbox") + 1], self.p("exit-outbox.db"))
        rc, r = self.go(["--kv", "--runlog", "/r/feed.jsonl", "--outbox", "/elsewhere/o.db"])
        c = r.calls[0]
        self.assertEqual(c[c.index("--outbox") + 1], "/elsewhere/o.db")
        rc, r = self.go(["--db", "/b/l.db", "--runlog", "/r/feed.jsonl"])
        self.assertNotIn(self.p("exit-outbox.db"), r.calls[0])


class Args(Base):
    def test_bad_flag_mixes_are_refused(self):
        cases = [
            (["--kv", "--db", "/b", "--runlog", "/r"], "REFUSED: --kv and --db are two stores, give one"),
            (["--runlog", "/r"], "REFUSED: --runlog needs --kv or --db"),
            (["--kv"], "REFUSED: --kv and --db need --runlog"),
            (["--db", "/b"], "REFUSED: --kv and --db need --runlog"),
            (["--runlog", "/r", "--kv", "--tickets", "/t"], "REFUSED: --runlog replaces --tickets, give one"),
            (["--runlog", "/r", "--db", "/b", "--outbox", "/o"], "REFUSED: --outbox needs --kv"),
            (["--outbox", "/o"], "REFUSED: --outbox needs --kv"),
        ]
        for args, line in cases:
            for extra in ([], ["--apply"]):
                self.out.clear()
                rc, r = self.go(args + extra)
                self.assertEqual(rc, 2, (args, self.out))
                self.assertEqual(self.out, [line], args)
                self.assertEqual(r.calls, [], args)
                self.assertEqual(self.logfile(), [], args)
        self.out.clear()
        exit_tick_run.main(["--print-cron", "--state-dir", self.sd, "--kv"], out=self.out.append)
        self.assertEqual(self.out, ["REFUSED: --kv and --db need --runlog"])


class Gate(Base):
    def test_apply_kv_without_3_clean_dry_runs_never_calls_the_runner(self):
        args = ["--kv", "--runlog", "/r/feed.jsonl", "--apply"]
        fresh_inputs(self.sd)
        for n in (0, 2):
            self.seed(n)
            self.out.clear()
            rc, r = self.go(args)
            self.assertEqual(rc, 2)
            self.assertEqual(self.out[0], "REFUSED: --apply needs 3 clean dry runs in a row")      # row 2346: then the dry run's own line follows
            self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", r.calls[0])
        self.seed(3)
        self.out.clear()
        rc, r = self.go(args)
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(len(r.calls), 1)
        self.assertEqual(r.calls[0][-1], "--apply")
        self.assertIn("--kv", r.calls[0])
        self.assertEqual(self.logfile()[-1]["mode"], "apply")
        # the stop file still stops the new mode
        Path(self.p("exit-tick.stop")).write_text("")
        rc, r = self.go(["--kv", "--runlog", "/r/feed.jsonl"])
        self.assertEqual((rc, r.calls), (0, []))
        self.assertEqual(self.logfile()[-1]["mode"], "stopped")


class Cron(unittest.TestCase):
    def test_print_cron_carries_the_flags_and_never_apply(self):
        out = []
        self.assertEqual(exit_tick_run.main(["--print-cron", "--state-dir", "/s"], out=out.append), 0)
        plain = list(out)
        self.assertEqual(len(plain), 2)
        self.assertNotIn("--kv", plain[1])
        out.clear()
        self.assertEqual(exit_tick_run.main(["--print-cron", "--state-dir", "/s", "--kv", "--runlog", "/r/f.jsonl", "--outbox", "/o/o.db"], out=out.append), 0)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0], plain[0])
        self.assertIn("--state-dir /s --kv --runlog /r/f.jsonl --outbox /o/o.db >>", out[1])
        self.assertTrue(out[1].startswith("14 * * * * timeout -k 10 600 flock -n "))
        self.assertNotIn("--apply", "\n".join(out))
        out.clear()
        self.assertEqual(exit_tick_run.main(["--print-cron", "--state-dir", "/s", "--db", "/b/l.db", "--runlog", "/r/f.jsonl"], out=out.append), 0)
        self.assertIn("--runlog /r/f.jsonl --db /b/l.db >>", out[1])
        self.assertNotIn("--kv", out[1])
        out.clear()
        self.assertEqual(exit_tick_run.main(["--print-cron", "--apply", "--kv", "--runlog", "/r", "--state-dir", "/s"], out=out.append), 2)
        self.assertEqual(out, ["REFUSED: --print-cron never takes --apply"])


class Hostile(Base):
    def test_runner_failures_are_not_checked_and_interrupts_propagate(self):
        args = ["--kv", "--runlog", "/r/feed.jsonl"]
        # the tool answers NOT CHECKED (exit 2) for a FIFO, a symlink or a missing run log: the wrapper keeps its run line and exit 2
        text = "NOT CHECKED: --runlog /r/feed.jsonl not read\n" + OK.replace("tickets=2 checked=1 jobs=1", "tickets=0 checked=0 jobs=0").replace("not_checked=0", "not_checked=1")
        rc, _ = self.go(args, FakeRunner(rc=2, text=text))
        self.assertEqual(rc, 2)
        self.assertEqual(self.out[0], "NOT CHECKED: --runlog /r/feed.jsonl not read")
        self.assertTrue(self.out[-1].endswith("tickets=0 checked=0 jobs=0 written=0 not_checked=1 exit=2"), self.out)
        self.assertEqual(self.logfile()[-1]["rc"], 2)
        for exc in (RuntimeError("x"), OSError("y"), ValueError("z")):
            self.out.clear()
            rc, _ = self.go(args, FakeRunner(exc=exc))
            self.assertEqual(rc, 2)
            self.assertEqual(self.out[0], "NOT CHECKED: exit_tick did not run (%s)" % type(exc).__name__)
            self.assertTrue(self.out[-1].endswith("exit=2"))
            self.assertFalse(any("Traceback" in x for x in self.out))
        for exc in (KeyboardInterrupt(), SystemExit(3)):
            with self.assertRaises(type(exc)):
                self.go(args, FakeRunner(exc=exc))


class Doc(unittest.TestCase):
    def test_install_doc_names_the_modes_and_drops_the_stale_text(self):
        doc = (ROOT / "docs" / "exit-tick-install.md").read_text()
        self.assertNotIn("No BUILD_EXIT_CHECKED writer is named yet", doc)
        self.assertNotIn("## First PR: dry only", doc)
        for w in ("--tickets", "--db", "--kv", "--runlog", "--outbox", "exit-outbox.db", "~/wo/venv/bin/python", "minute 9", "minute 14", "exit_facts", "--apply"):
            self.assertIn(w, doc, w)
        self.assertRegex(doc, r"`heartbeat\.JOBS` (lists|has) `exit_tick_run`")

    def test_docstring_keeps_the_pinned_sentence_and_names_the_flags(self):
        d = exit_tick_run.__doc__
        self.assertIn("Without --db, exit_tick has no writer", d)
        for f in ("--runlog", "--kv", "--db", "--outbox"):
            self.assertIn(f, d, f)


if __name__ == "__main__":
    unittest.main()
