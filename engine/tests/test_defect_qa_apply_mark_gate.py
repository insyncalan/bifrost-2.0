"""Row 2424 follow-up (Romanoff NOT-COMPLETE done-check on adb2c9e1, AP5; Wanda WO-M85602): an apply that exits 2 only because single tickets stay NOT CHECKED (1366, 2403) must not close the gate again.
The wrappers mark such an apply line ticket_nc: true too, and clean_dry_runs(skip_applied=True) sets that trailing apply line aside like an apply with rc 0, so the three clean dry runs before it still count.
An apply rc 2 without the real true mark, or with any other rc, still does not count. Fake runners and temp state folders only."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import exit_tick_run as E  # noqa: E402
import qa_facts_run as F  # noqa: E402
import qa_tick_run as T  # noqa: E402
TICK = "QA tick (live): seen 3, started 0, applied 1, not checked 1: 9 order\n"
ONE = "NOT CHECKED: ticket 9: no facts for the ticket\n"
NOW = lambda: datetime.datetime(2026, 12, 31, 23, 30)  # noqa: E731
DRY = {"mode": "dry", "rc": 0}


def write_log(entries):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x-runs.jsonl")
    with open(p, "w") as f:
        for e in entries:
            f.write(json.dumps(dict({"ts": "2026-12-31 23:20", "job": "x"}, **e)) + "\n")
    return p


class Gate(unittest.TestCase):
    def test_three_dry_then_an_apply_rc_2_with_the_mark_is_still_clean(self):
        self.assertTrue(E.clean_dry_runs(write_log([DRY] * 3 + [{"mode": "apply", "rc": 2, "ticket_nc": True}]), skip_applied=True))

    def test_an_apply_rc_0_and_an_apply_rc_2_with_the_mark_are_both_set_aside(self):
        log = write_log([DRY] * 3 + [{"mode": "apply", "rc": 0}, {"mode": "apply", "rc": 2, "ticket_nc": True}])
        self.assertTrue(E.clean_dry_runs(log, skip_applied=True))

    def test_the_mark_beside_a_dry_run_is_not_enough_without_three_dry(self):
        self.assertFalse(E.clean_dry_runs(write_log([DRY] * 2 + [{"mode": "apply", "rc": 2, "ticket_nc": True}]), skip_applied=True))

    def test_an_apply_rc_2_without_the_mark_still_closes_the_gate(self):
        self.assertFalse(E.clean_dry_runs(write_log([DRY] * 3 + [{"mode": "apply", "rc": 2}]), skip_applied=True))

    def test_only_a_real_true_with_rc_2_counts(self):
        for bad in ("yes", 1, "true", None):
            self.assertFalse(E.clean_dry_runs(write_log([DRY] * 3 + [{"mode": "apply", "rc": 2, "ticket_nc": bad}]), skip_applied=True), bad)
        for rc in (1, 3, -1):
            self.assertFalse(E.clean_dry_runs(write_log([DRY] * 3 + [{"mode": "apply", "rc": rc, "ticket_nc": True}]), skip_applied=True), rc)

    def test_without_skip_applied_the_apply_line_is_not_set_aside(self):
        self.assertFalse(E.clean_dry_runs(write_log([DRY] * 3 + [{"mode": "apply", "rc": 2, "ticket_nc": True}])))


class Wrappers(unittest.TestCase):
    def run_apply(self, mod, text, rc):
        with tempfile.TemporaryDirectory() as t:
            sd = os.path.join(t, "state")
            os.makedirs(sd)
            bodies = os.path.join(t, "bodies.json")
            with open(bodies, "w") as f:
                f.write("{}")
            with open(os.path.join(sd, "qa-facts.json"), "w") as f:
                f.write("{}")
            logname = "qa_facts_run-runs.jsonl" if mod is F else "qa_tick-runs.jsonl"
            with open(os.path.join(sd, logname), "w") as f:
                for _ in range(3):
                    f.write(json.dumps({"ts": "2026-12-31 23:20", "job": "x", "mode": "dry", "rc": 0}) + "\n")

            def runner(cmd):
                if os.path.basename(cmd[1]) in ("qa_facts_make.py", "qa_scope.py"):
                    return 0, "ok line\n"
                return rc, text
            argv = (["--state-dir", sd, "--bodies", bodies, "--repo", "/r", "--runs", os.path.join(t, "runs")] if mod is F else ["--job", "qa_tick", "--state-dir", sd]) + ["--apply"]
            with contextlib.redirect_stderr(io.StringIO()):
                code = mod.main(argv, runner=runner, now=NOW, out=lambda x: None)
            with open(os.path.join(sd, logname)) as f:
                entries = [json.loads(x) for x in f if x.strip()]
        return code, entries[-1]

    def test_both_wrappers_mark_a_ticket_only_apply_and_keep_exit_2(self):
        for mod in (F, T):
            code, last = self.run_apply(mod, TICK + ONE, 2)
            self.assertEqual((code, last["mode"], last["rc"]), (2, "apply", 2), mod.__name__)
            self.assertIs(last.get("ticket_nc"), True, mod.__name__)

    def test_both_wrappers_do_not_mark_an_apply_with_a_whole_batch_not_checked(self):
        for mod in (F, T):
            code, last = self.run_apply(mod, TICK + ONE + "NOT CHECKED: the KV rows could not be read (OSError)\n", 2)
            self.assertEqual(code, 2)
            self.assertNotIn("ticket_nc", last, mod.__name__)


if __name__ == "__main__":
    unittest.main()
