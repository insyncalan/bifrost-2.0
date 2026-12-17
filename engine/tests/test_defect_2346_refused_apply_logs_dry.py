"""Row 2346: an --apply refused ONLY by the 3-clean-dry-runs guard still runs the DRY command and logs one dry line (exit stays 2), so the gate can fill.
ready_tick_run and exit_tick_run, with injected fake runner and clock; nothing real is started."""
import json
import os
import sys
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import exit_tick_run  # noqa: E402
import ready_tick_run  # noqa: E402
import test_exit_tick_run as ex  # noqa: E402
import test_ready_tick_run as rd  # noqa: E402

REFUSED = "REFUSED: --apply needs 3 clean dry runs in a row"


class Ready(rd.Base):
    def test_ready_refused_apply_runs_the_dry_command_and_logs_one_dry_line(self):
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        self.assertEqual(rc, 2)
        self.assertTrue(self.out[0].startswith(REFUSED), self.out)
        self.assertEqual(len(r.calls), 1)
        log = self.log_lines()
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0]["mode"], log[0]["rc"]), ("dry", 0))
        self.assertTrue(log[0]["summary"].startswith("ready_fix_tick "), log)

    def test_the_gate_fills_by_itself_after_three_clean_refused_applies(self):
        for _ in range(3):
            rc, r = self.run_it(["--apply", "--requester", "jarvis"])
            self.assertEqual(rc, 2)
            self.assertNotIn("--apply", r.calls[0])
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        self.assertIn("--apply", r.calls[0])      # the 4th passes the guard and takes the apply path
        self.assertEqual(self.log_lines()[-1]["mode"], "apply")

    def test_a_refused_apply_dry_run_has_no_apply_flags(self):
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        c = r.calls[0]
        self.assertEqual(c[1:], ["tools/ready_fix_tick.py", "--kv"])
        for bad in ("--apply", "--state", "--requester", "--status-field", "--board-json", "--options"):
            self.assertNotIn(bad, c)

    def test_a_refused_apply_with_a_bad_dry_run_does_not_open_the_gate(self):
        for bad in (rd.FakeRunner(rc=1), rd.FakeRunner(rc=2), rd.FakeRunner(text=rd.SUMMARY.replace("not_checked=0", "not_checked=2"))):
            self.seed([])
            for _ in range(3):
                self.run_it(["--apply", "--requester", "jarvis"], runner=bad)
            self.assertFalse(ready_tick_run.clean_dry_runs(self.p("ready-tick-runs.jsonl"), rd.NOW), bad.rc)
            rc, r = self.run_it(["--apply", "--requester", "jarvis"], runner=rd.FakeRunner())
            self.assertEqual(rc, 2)
            self.assertNotIn("--apply", r.calls[0])

    def test_the_other_refusals_run_nothing_and_log_nothing(self):
        cases = [(["--apply"], {}), (["--apply", "--requester", "j", "--status-field", "0"], {})]
        for args, _ in cases:
            self.seed(self.clean())
            before = self.log_lines()
            rc, r = self.run_it(args)
            self.assertEqual((rc, r.calls), (2, []), args)
            self.assertEqual(self.log_lines(), before, args)
        os.remove(self.p("items.json"))      # a missing board file: nothing runs, nothing logged
        self.seed(self.clean())
        before = self.log_lines()
        rc, r = self.run_it(["--apply", "--requester", "j"])
        self.assertEqual((rc, r.calls), (2, []))
        self.assertEqual(self.log_lines(), before)


class Exit(unittest.TestCase):
    def setUp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd, self.out = d.name, []

    def p(self, n):
        return os.path.join(self.sd, n)

    def go(self, args, runner=None):
        runner = runner or ex.FakeRunner()
        rc = exit_tick_run.main(["--state-dir", self.sd] + args, runner=runner, now=lambda: ex.NOW, out=self.out.append)
        return rc, runner

    def log(self):
        f = self.p("exit-tick-runs.jsonl")
        return [json.loads(x) for x in Path(f).read_text().splitlines()] if os.path.isfile(f) else []

    def test_exit_refused_apply_runs_the_dry_command_and_logs_one_dry_line(self):
        ex.fresh_inputs(self.sd)
        rc, r = self.go(["--apply"])
        self.assertEqual(rc, 2)
        self.assertTrue(self.out[0].startswith(REFUSED), self.out)
        self.assertEqual(len(r.calls), 1)
        self.assertNotIn("--apply", r.calls[0])
        log = self.log()
        self.assertEqual(len(log), 1)
        self.assertEqual((log[0]["mode"], log[0]["rc"]), ("dry", 0))

    def test_the_gate_fills_by_itself_after_three_clean_refused_applies(self):
        ex.fresh_inputs(self.sd)
        for _ in range(3):
            rc, r = self.go(["--apply"])
            self.assertEqual(rc, 2)
            self.assertNotIn("--apply", r.calls[0])
        rc, r = self.go(["--apply"])
        self.assertIn("--apply", r.calls[0])
        self.assertEqual(self.log()[-1]["mode"], "apply")

    def test_a_refused_apply_dry_run_has_no_apply_flags(self):
        rc, r = self.go(["--apply"])
        self.assertNotIn("--apply", r.calls[0])

    def test_a_refused_apply_with_a_bad_dry_run_does_not_open_the_gate(self):
        ex.fresh_inputs(self.sd)
        for bad in (ex.FakeRunner(rc=2), ex.FakeRunner(text="exit_tick tickets=2 checked=0 jobs=0 written=0 not_checked=2")):      # row 2365: nothing checkable
            Path(self.p("exit-tick-runs.jsonl")).write_text("")
            for _ in range(3):
                self.go(["--apply"], runner=bad)
            rc, r = self.go(["--apply"])
            self.assertEqual(rc, 2)
            self.assertNotIn("--apply", r.calls[0])

    def test_the_other_refusals_run_nothing_and_log_nothing(self):
        D = {"ts": "2026-12-02 09:14", "mode": "dry", "rc": 0, "summary": "exit-tick-run x tickets=1 checked=1 jobs=0 written=0 not_checked=0 exit=0"}
        Path(self.p("exit-tick-runs.jsonl")).write_text("".join(json.dumps(D) + "\n" for _ in range(3)))
        before = self.log()
        rc, r = self.go(["--apply"])      # gate passes but the inputs are missing: locked, nothing runs, nothing logged
        self.assertEqual((rc, r.calls), (2, []))
        self.assertTrue(any(x.startswith("NOT CHECKED: --apply is locked") for x in self.out), self.out)
        self.assertEqual(self.log(), before)


if __name__ == "__main__":
    unittest.main()
