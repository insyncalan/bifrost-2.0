"""The 3-clean-dry gate (exit_tick_run.clean_dry_runs, used by qa_facts_run and qa_tick_run) counts a dry pass of qa_tick as clean for the checked tickets when its only NOT CHECKED lines each name one ticket and at least one ticket was checked.
The run log keeps the true exit code (2) and adds ticket_nc: true; nothing else (no REFUSED, a NOT CHECKED about the KV or the files, every ticket NOT CHECKED, an apply pass) counts.
Fake runners, temp state folders, no real tool, KV or clock."""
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
TICK = "QA tick (shadow): seen 3, started 0, applied 0, not checked 1: 9 order\n"
ONE = "NOT CHECKED: ticket 9: no facts for the ticket\n"
NOW = lambda: datetime.datetime(2026, 12, 31, 18, 30)  # noqa: E731


class Gate(unittest.TestCase):
    def log(self, entries):
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, True))
        p = os.path.join(d, "x-runs.jsonl")
        with open(p, "w") as f:
            for e in entries:
                f.write(json.dumps(dict({"ts": "2026-12-31 18:20", "job": "x"}, **e)) + "\n")
        return p

    def test_three_dry_runs_with_ticket_nc_are_clean(self):
        p = self.log([{"mode": "dry", "rc": 2, "ticket_nc": True}] * 3)
        self.assertTrue(E.clean_dry_runs(p, skip_applied=True))

    def test_a_dry_exit_2_without_the_mark_is_not_clean(self):
        p = self.log([{"mode": "dry", "rc": 0}, {"mode": "dry", "rc": 2}, {"mode": "dry", "rc": 0}])
        self.assertFalse(E.clean_dry_runs(p, skip_applied=True))

    def test_only_a_real_true_counts(self):
        for bad in ("yes", 1, "true", None):
            p = self.log([{"mode": "dry", "rc": 2, "ticket_nc": bad}] * 3)
            self.assertFalse(E.clean_dry_runs(p, skip_applied=True), bad)

    def test_the_mark_never_makes_other_exit_codes_clean(self):
        for rc in (1, 3, -1):
            p = self.log([{"mode": "dry", "rc": rc, "ticket_nc": True}] * 3)
            self.assertFalse(E.clean_dry_runs(p, skip_applied=True), rc)

    def test_an_apply_line_with_the_mark_is_not_a_clean_dry(self):
        p = self.log([{"mode": "dry", "rc": 0}, {"mode": "dry", "rc": 0}, {"mode": "apply", "rc": 2, "ticket_nc": True}])
        self.assertFalse(E.clean_dry_runs(p, skip_applied=True))


class Helper(unittest.TestCase):
    def test_one_ticket_per_line_beside_a_checked_ticket(self):
        self.assertTrue(E.ticket_only_checked(TICK + ONE))

    def test_two_tickets_each_named_once(self):
        self.assertTrue(E.ticket_only_checked("QA tick (shadow): seen 3, started 0, applied 0, not checked 2: 8 a; 9 b\n" + ONE + "NOT CHECKED: ticket 8: no facts for the ticket\n"))

    def test_every_ticket_not_checked_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked("QA tick (shadow): seen 1, started 0, applied 0, not checked 1: 9 order\n" + ONE))

    def test_a_line_that_names_no_ticket_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked(TICK + ONE + "NOT CHECKED: the KV rows could not be read (OSError)\n"))

    def test_a_refused_line_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked(TICK + ONE + "REFUSED: the head moved\n"))

    def test_no_not_checked_line_or_no_tick_line_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked("QA tick (shadow): seen 3, started 0, applied 0, not checked 0\n"))      # WO-M85367: TICK itself (names in the tick line) is now clean, see test_defect_qa_tick_named_nc_gate
        self.assertFalse(E.ticket_only_checked(ONE))
        self.assertFalse(E.ticket_only_checked(""))
        self.assertFalse(E.ticket_only_checked(None))

    def test_a_ticket_word_inside_text_is_not_a_ticket_line(self):
        self.assertFalse(E.ticket_only_checked(TICK + "NOT CHECKED: ticketing is down\n"))
        self.assertFalse(E.ticket_only_checked(TICK + "NOT CHECKED: ticket x: bad\n"))


class Wrappers(unittest.TestCase):
    def run_wrapper(self, mod, argv_extra, step_text, step_rc, apply=False):
        with tempfile.TemporaryDirectory() as t:
            sd = os.path.join(t, "state")
            os.makedirs(sd)
            bodies = os.path.join(t, "bodies.json")
            with open(bodies, "w") as f:
                json.dump({}, f)
            with open(os.path.join(sd, "qa-facts.json"), "w") as f:
                f.write("{}")

            def runner(cmd):
                if os.path.basename(cmd[1]) in ("qa_facts_make.py", "qa_scope.py"):
                    return 0, "ok line\n"
                return step_rc, step_text
            if mod is F:
                argv = ["--state-dir", sd, "--bodies", bodies, "--repo", "/r", "--runs", os.path.join(t, "runs")]
            else:
                argv = ["--job", "qa_tick", "--state-dir", sd]
            with contextlib.redirect_stderr(io.StringIO()):
                code = mod.main(argv + list(argv_extra), runner=runner, now=NOW, out=lambda x: None)
            logname = "qa_facts_run-runs.jsonl" if mod is F else "qa_tick-runs.jsonl"
            with open(os.path.join(sd, logname)) as f:
                entries = [json.loads(x) for x in f if x.strip()]
        return code, entries

    def test_both_wrappers_log_the_mark_for_a_ticket_only_dry_and_keep_exit_2(self):
        for mod in (F, T):
            code, entries = self.run_wrapper(mod, [], TICK + ONE, 2)
            self.assertEqual(code, 2, mod.__name__)
            self.assertEqual(entries[-1]["mode"], "dry")
            self.assertEqual(entries[-1]["rc"], 2)
            self.assertIs(entries[-1].get("ticket_nc"), True, mod.__name__)

    def test_both_wrappers_log_no_mark_for_a_whole_batch_not_checked(self):
        for mod in (F, T):
            code, entries = self.run_wrapper(mod, [], TICK + ONE + "NOT CHECKED: the KV rows could not be read (OSError)\n", 2)
            self.assertEqual(code, 2)
            self.assertNotIn("ticket_nc", entries[-1], mod.__name__)

    def test_a_clean_dry_logs_no_mark(self):
        for mod in (F, T):
            code, entries = self.run_wrapper(mod, [], "QA tick (shadow): seen 3, started 0, applied 0, not checked 0\n", 0)
            self.assertEqual(code, 0)
            self.assertNotIn("ticket_nc", entries[-1], mod.__name__)


if __name__ == "__main__":
    unittest.main()
