"""Row 2271: tools/plan_tick_run.py, the scheduled runner of tools/plan_tick.py (dry unless a person made DIR/plan-tick.apply). The subprocess call is stubbed:
plan_tick.py is never started (it opens the live KV even on a dry run); no network, no real cron."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

SUMMARY = "plan-tick 2026-12-08 22:00 mode=dry rows=3 planned=3 written=0 not_checked=0"


def tool():
    import plan_tick_run
    return plan_tick_run


class Fake:
    def __init__(self, rc=0, text=SUMMARY):
        self.calls, self.rc, self.text = [], rc, text

    def __call__(self, argv, timeout, env):
        self.calls.append(list(argv))
        return self.rc, self.text


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.lines = []
        self.now = datetime.datetime(2026, 12, 8, 22, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))

    def go(self, fake, extra=()):
        return tool().main(["--state-dir", self.sd, "--plan", os.path.join(self.sd, "plan.json")] + list(extra), run=fake, now=self.now, out=self.lines.append)


class PlanTickRun(Base):
    def test_no_apply_file_runs_plan_tick_dry_with_no_apply_argument(self):
        fake = Fake()
        self.assertEqual(self.go(fake), 0)
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(fake.calls[0].count("--apply"), 0)
        self.assertTrue(fake.calls[0][1].endswith(os.path.join("tools", "plan_tick.py")))
        self.assertRegex(self.lines[-1], r"^plan-tick .* mode=dry ")

    def test_apply_file_must_be_a_regular_file_else_dry_with_one_not_checked_line(self):
        Path(self.sd, "plan-tick.apply").write_text("")
        fake = Fake()
        self.go(fake)
        self.assertEqual(fake.calls[0].count("--apply"), 1)
        self.assertEqual([x for x in self.lines if x.startswith("NOT CHECKED")], [])
        os.unlink(os.path.join(self.sd, "plan-tick.apply"))
        os.symlink(os.path.join(self.sd, "elsewhere"), os.path.join(self.sd, "plan-tick.apply"))
        self.lines.clear()
        fake = Fake()
        self.go(fake)
        self.assertEqual(fake.calls[0].count("--apply"), 0)
        self.assertEqual([x for x in self.lines if x.startswith("NOT CHECKED")], ["NOT CHECKED: plan-tick.apply is not a regular file, run is dry"])

    def test_stop_file_beats_the_apply_file_and_starts_nothing(self):
        for with_apply in (False, True):
            d = tempfile.mkdtemp(dir=self.sd)
            Path(d, "plan-tick.stop").write_text("")
            if with_apply:
                Path(d, "plan-tick.apply").write_text("")
            fake, lines = Fake(), []
            rc = tool().main(["--state-dir", d, "--plan", "p.json"], run=fake, now=self.now, out=lines.append)
            self.assertEqual((rc, len(fake.calls)), (0, 0))
            log = Path(d, "plan-tick-runs.jsonl").read_text().splitlines()
            self.assertEqual(len(log), 1)
            e = json.loads(log[0])
            self.assertEqual((e["mode"], e["rc"]), ("stopped", 0))

    def test_print_cron_prints_two_lines_writes_nothing_and_never_carries_apply(self):
        Path(self.sd, "plan-tick.apply").write_text("")
        before = sorted(os.listdir(self.sd))
        fake = Fake()
        self.assertEqual(self.go(fake, ["--print-cron"]), 0)
        self.assertEqual(len(self.lines), 2)
        self.assertTrue(self.lines[0].startswith("#"))
        self.assertTrue(self.lines[1].startswith("*/5 "))
        self.assertEqual("".join(self.lines).count("--apply"), 0)
        self.assertEqual((sorted(os.listdir(self.sd)), fake.calls), (before, []))

    def test_install_doc_has_the_proof_command_and_the_kill_switch(self):
        doc = Path(ROOT, "docs", "plan-tick-install.md").read_text()
        self.assertEqual(doc.count("\n## Proof\n"), 1)
        proof = doc.split("\n## Proof\n")[1]
        self.assertIn("~/wo/venv/bin/python tools/plan_tick_run.py --state-dir DIR --plan FILE", proof)
        self.assertIn("plan-tick <ts> mode=dry rows=<n> planned=<n> written=0 not_checked=0", proof)
        self.assertIn("touch DIR/plan-tick.stop", doc)
        self.assertIn("DIR/plan-tick.apply", proof)


if __name__ == "__main__":
    unittest.main()
