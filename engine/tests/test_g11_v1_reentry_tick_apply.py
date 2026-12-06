"""clark-plan #2111 (G11): tools/qa_tick_run.py gets an apply path for reentry_tick behind the same gate as the other jobs
(clean dry runs at the end of reentry_tick-runs.jsonl, stop file, flock). tools/reentry_tick.py is not changed. Runner, clock and state folder are fakes."""
import datetime
import fcntl
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import qa_tick_run  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 6, 9, 43, tzinfo=DUBAI)
PY = "/opt/py/bin/python"
JOB = "reentry_tick"
CLEAN = {"ts": "x", "job": JOB, "mode": "dry", "rc": 0}


class FakeRunner:
    def __init__(self, rc=0, text=""):
        self.rc, self.text, self.calls = rc, text, []

    def __call__(self, cmd):
        self.calls.append(list(cmd))
        return self.rc, self.text


class ReentryApply(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd, self.out = d.name, []

    def p(self, n):
        return os.path.join(self.sd, n)

    def go(self, args=(), runner=None):
        runner = runner or FakeRunner()
        rc = qa_tick_run.main(["--job", JOB, "--state-dir", self.sd, "--python", PY] + list(args), runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, runner

    def seed(self, entries):
        Path(self.p(JOB + "-runs.jsonl")).write_text("".join(json.dumps(e) + "\n" for e in entries))

    def log(self):
        return [json.loads(x) for x in Path(self.p(JOB + "-runs.jsonl")).read_text().splitlines()]

    def test_apply_after_three_clean_dry_runs_passes_apply_to_the_tool(self):
        self.seed([CLEAN] * 3)
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 0)
        self.assertEqual(r.calls, [[PY, "tools/reentry_tick.py", "--kv", "--apply"]])
        self.assertEqual(self.log()[-1], {"ts": "2026-12-06 09:43", "job": JOB, "mode": "apply", "rc": 0})
        self.assertEqual(self.out[-1], "qa-tick-run 2026-12-06 09:43 job=reentry_tick mode=apply exit=0 lines=0")

    def test_apply_keeps_the_other_arguments_and_dry_has_no_apply(self):
        self.seed([CLEAN] * 3)
        rc, r = self.go(["--apply", "--lead", "stark", "--have", "3", "--limit", "5", "--queue", "/q.json"])
        self.assertEqual(r.calls[0], [PY, "tools/reentry_tick.py", "--kv", "--queue", "/q.json", "--lead", "stark", "--have", "3", "--limit", "5", "--apply"])
        rc, r = self.go()
        self.assertNotIn("--apply", r.calls[0])

    def test_apply_apply_apply_keeps_the_gate_open(self):
        self.seed([CLEAN] * 3)
        for i in range(3):
            self.out.clear()
            rc, r = self.go(["--apply"])
            self.assertEqual((rc, len(r.calls)), (0, 1), "apply run %d" % (i + 1))
            self.assertEqual(r.calls[0][-1], "--apply")
        self.assertEqual([e["mode"] for e in self.log()], ["dry"] * 3 + ["apply"] * 3)

    def test_a_failed_apply_closes_the_gate_again(self):
        self.seed([CLEAN] * 3)
        rc, r = self.go(["--apply"], FakeRunner(rc=2))
        self.assertEqual((rc, len(r.calls)), (2, 1))
        self.out.clear()
        rc, r = self.go(["--apply"])
        self.assertEqual((rc, r.calls, self.out), (2, [], ["REFUSED: --apply needs 3 clean dry runs in a row"]))

    def test_apply_is_refused_without_clean_dry_runs(self):
        for seed in ([], [CLEAN, CLEAN], [CLEAN, dict(CLEAN, rc=1), CLEAN], [CLEAN, CLEAN, dict(CLEAN, mode="apply")]):
            self.out.clear()
            self.seed(seed)
            rc, r = self.go(["--apply"])
            self.assertEqual((rc, r.calls, self.out), (2, [], ["REFUSED: --apply needs 3 clean dry runs in a row"]), seed)

    def test_the_stop_file_stops_apply(self):
        self.seed([CLEAN] * 3)
        Path(self.p(JOB + ".stop")).write_text("")
        rc, r = self.go(["--apply"])
        self.assertEqual((rc, r.calls), (0, []))
        self.assertEqual(self.out, ["qa-tick-run stopped: %s is present, nothing run" % self.p(JOB + ".stop")])

    def test_a_held_lock_stops_apply(self):
        self.seed([CLEAN] * 3)
        fd = os.open(self.p(JOB + ".lock"), os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            rc, r = self.go(["--apply"])
        finally:
            os.close(fd)
        self.assertEqual((rc, r.calls, self.out), (0, [], ["qa-tick-run busy: another run holds the lock, nothing done"]))

    def test_print_cron_still_refuses_apply(self):
        out = []
        rc = qa_tick_run.main(["--print-cron", "--job", JOB, "--state-dir", self.sd, "--apply"], out=out.append)
        self.assertEqual((rc, out), (2, ["REFUSED: --print-cron never takes --apply"]))

    def test_install_doc(self):
        text = Path(ROOT, "docs", "reentry-tick-install.md").read_text()
        for needle in ("tools/reentry_tick.py", "reentry_tick-runs.jsonl", "reentry_tick.stop", "reentry_tick.lock", "reentry_tick.cron.lock",
                       "--print-cron", "--apply", "3 clean dry runs", "~/wo/venv/bin/python", "## NOT CHECKED"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
