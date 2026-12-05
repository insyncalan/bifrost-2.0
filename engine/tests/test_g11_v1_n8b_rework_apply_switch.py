"""Row NEW-N8b: rework_tick_run gets an apply switch file (a person creates it) and a watched beat. Fakes only: no live KV, GitHub or clock; the switch file is made only inside a temp dir."""
import datetime
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat, heartbeat_notify

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rework_tick_run as rtr  # noqa: E402

TICK_DOC = json.dumps({"queue": [{"ticket": "1"}, {"ticket": "2"}], "jobs": [{"ticket": "2"}], "not_checked": []})
NOW = datetime.datetime(2026, 12, 3, 9, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
NC_SWITCH = "NOT CHECKED: rework-tick.apply is not a regular file, run is dry"


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.calls = []

    def fake(self, prod=(0, "wrote\n"), tick=(0, TICK_DOC)):
        def run(cmd, timeout, env):
            self.calls.append(cmd)
            return prod if "rework_prs.py" in cmd[1] else tick
        return run

    def go(self, run, *extra):
        lines = []
        rc = rtr.main(["--state-dir", self.dir, "--checkout", "/co"] + list(extra), run=run, now=NOW, out=lines.append)
        return rc, lines

    def p(self, name):
        return os.path.join(self.dir, name)

    def log(self):
        with open(self.p("rework-tick-runs.jsonl")) as f:
            return [json.loads(x) for x in f]


class Switch(Base):
    def test_no_file_means_dry_and_the_same_command_as_main(self):
        rc, lines = self.go(self.fake())
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["rework-tick-run 2026-12-03 09:05 mode=dry tickets=2 jobs=1 not_checked=0 exit=0"])
        self.assertEqual(self.calls[1], ["python3", "/co/tools/rework_tick.py", "--kv", "--prs", self.p("rework-prs.json")])
        self.assertEqual(sum(c.count("--apply") + c.count("--outbox") for c in self.calls), 0)
        self.assertEqual(self.log()[0]["mode"], "dry")

    def test_a_regular_apply_file_adds_apply_and_outbox_to_the_tick_only(self):
        open(self.p("rework-tick.apply"), "w").close()
        rc, lines = self.go(self.fake())
        self.assertEqual(rc, 0)
        self.assertEqual(lines, ["rework-tick-run 2026-12-03 09:05 mode=apply tickets=2 jobs=1 not_checked=0 exit=0"])
        self.assertEqual(self.calls[1], ["python3", "/co/tools/rework_tick.py", "--kv", "--prs", self.p("rework-prs.json"), "--apply", "--outbox", self.p("rework-outbox.sqlite")])
        self.assertEqual(self.log()[0]["mode"], "apply")
        self.assertFalse(os.path.lexists(self.p("rework-outbox.sqlite")))      # the fake tick wrote nothing; this code never creates it

    def test_the_producer_never_gets_apply(self):
        for make in (False, True):
            self.calls.clear()
            if make:
                open(self.p("rework-tick.apply"), "w").close()
            self.go(self.fake())
            self.assertNotIn("--apply", self.calls[0])
            self.assertNotIn("--outbox", self.calls[0])

    def test_stop_file_wins_over_the_apply_file(self):
        open(self.p("rework-tick.apply"), "w").close()
        open(self.p("rework-tick.stop"), "w").close()
        rc, lines = self.go(self.fake())
        self.assertEqual((rc, self.calls, len(lines)), (0, [], 1))
        self.assertEqual(self.log()[-1]["mode"], "stopped")

    def test_apply_mode_keeps_the_exit_rules(self):
        open(self.p("rework-tick.apply"), "w").close()
        rc, lines = self.go(self.fake(tick=(2, TICK_DOC)))
        self.assertEqual((rc, lines[-1].endswith("exit=2"), "mode=apply" in lines[-1]), (2, True, True))
        for tick, why in (((1, TICK_DOC), "rework_tick.py exit 1"), ((0, ""), "rework_tick.py printed nothing"), ((0, "not json"), "rework_tick.py output not readable")):
            rc, lines = self.go(self.fake(tick=tick))
            self.assertEqual(rc, 2)
            self.assertEqual(lines[0], "NOT CHECKED: rework run did not complete (%s)" % why)
            self.assertIn("mode=apply", lines[-1])
            self.assertEqual(self.log()[-1]["mode"], "apply")


class Cron(unittest.TestCase):
    def test_print_cron_never_carries_the_switch(self):
        lines = []
        self.assertEqual(rtr.main(["--print-cron", "--state-dir", "/s", "--checkout", "/co", "--python", "/py"], out=lines.append), 0)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1], "*/5 * * * * flock -n /s/rework-tick.cron.lock timeout -k 10 600 /py /co/tools/rework_tick_run.py --state-dir /s --checkout /co >> /s/logs/rework-tick.out 2>&1")
        for x in lines:
            self.assertNotIn("--apply", x)
            self.assertNotIn("--outbox", x)


class Hostile(Base):
    def test_symlink_dir_and_fifo_switch_are_dry_and_never_opened(self):
        sw = self.p("rework-tick.apply")
        target = self.p("elsewhere")
        open(target, "w").close()
        makers = (lambda: os.symlink(target, sw), lambda: os.mkdir(sw), lambda: os.mkfifo(sw))
        for mk in makers:
            if os.path.lexists(sw):
                os.rmdir(sw) if os.path.isdir(sw) and not os.path.islink(sw) else os.unlink(sw)
            mk()
            self.calls.clear()
            rc, lines = self.go(self.fake())      # a FIFO opened for reading would hang here
            self.assertEqual(rc, 0)
            self.assertEqual(lines[0], NC_SWITCH)
            self.assertIn("mode=dry", lines[-1])
            self.assertEqual(len(lines), 2)
            self.assertEqual(self.calls[1], ["python3", "/co/tools/rework_tick.py", "--kv", "--prs", self.p("rework-prs.json")])
            self.assertEqual(self.log()[-1]["mode"], "dry")

    def test_bad_output_is_one_not_checked_line_and_interrupts_propagate(self):
        open(self.p("rework-tick.apply"), "w").close()
        bad = ["x" * 3000000, "�\x00\xff garbage", '{"queue": NaN, "jobs": [], "not_checked": []}', "[" * 100000, '{"queue": ' * 5000]
        for text in bad:
            rc, lines = self.go(self.fake(tick=(0, text)))
            self.assertEqual(rc, 2, text[:20])
            self.assertEqual(sum(l.startswith("NOT CHECKED") for l in lines), 1)
            self.assertFalse(any("Traceback" in l for l in lines))
        for exc in (RecursionError, MemoryError):
            def run(cmd, timeout, env, exc=exc):
                raise exc()
            rc, lines = self.go(run)
            self.assertEqual((rc, sum(l.startswith("NOT CHECKED") for l in lines)), (2, 1))
        for exc in (KeyboardInterrupt, SystemExit):
            def run(cmd, timeout, env, exc=exc):
                raise exc()
            with self.assertRaises(exc):
                self.go(run)


class Jobs(unittest.TestCase):
    def test_rework_tick_run_is_a_watched_job_every_5_minutes(self):
        self.assertEqual(heartbeat.JOBS["rework_tick_run"], dict(interval=300, at="1-56/5 *", tz="UTC", schedule="every 5 minutes"))
        with open(os.path.join(ROOT, "tools", "rework_tick_run.py")) as f:
            last = [l for l in f.read().splitlines() if l.strip()][-1]
        self.assertEqual(last.strip(), 'sys.exit(heartbeat.run("rework_tick_run", main, os.environ.get("BIFROST_HEARTBEATS")))')
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "beats.jsonl"
            t0 = 1_700_000_000
            heartbeat.write(path, "rework_tick_run", t0, "ok")
            self.assertEqual([m for m in heartbeat_notify.missed(path, t0 + 600) if m["job"] == "rework_tick_run"], [])
            got = [m for m in heartbeat_notify.missed(path, t0 + 601) if m["job"] == "rework_tick_run"]
            self.assertEqual(got, [{"job": "rework_tick_run", "last_ts": t0, "age": 601, "limit": 600}])


class Doc(unittest.TestCase):
    def test_install_doc_names_the_switch_file_and_the_person_step(self):
        with open(os.path.join(ROOT, "docs", "rework-tick-install.md")) as f:
            doc = f.read()
        self.assertIn("rework-tick.apply", doc)
        self.assertIn("rework-outbox.sqlite", doc)
        self.assertRegex(doc, r"--apply[^\n]*person[^\n]*3 clean dry runs")
        self.assertRegex(doc, r"(?i)remov|delete")
        self.assertNotIn("The tool has no `--apply` flag", doc)
        self.assertIsNone(re.search(r"\b(Alan|Wanda|Jarvis|Romanoff|Hawkeye|Cap|Parker|Stark)\b", doc))


if __name__ == "__main__":
    unittest.main()
