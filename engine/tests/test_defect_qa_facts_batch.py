"""P0 (Wanda WO-M74491, Jarvis files the row): tools/qa_facts_run.py stopped the WHOLE pass when qa_facts_make or qa_scope exited 2 because one ticket was NOT CHECKED, although both tools leave that ticket out and
write the facts of the others (17 S3 rows on 1366/2403 got no facts). AP1 a step that exits 2 after doing its write (qa_facts_make: a `wrote N` / `would write N` line, qa_scope: `added scope to` / `would add scope to`) whose only
NOT CHECKED lines name one ticket each ("NOT CHECKED: ticket ...") does NOT stop the pass: the later steps run on the file with the checked tickets and the ticket lines are printed. AP2 a step that did not do its write (the
facts file not written, the KV unread, a REFUSED, no write line) still stops the pass, stopped=<step>. AP3 exit 1 and a crash are unchanged. Fake runner with the real tools' output lines; no KV, no QA box."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import qa_facts_run as W  # noqa: E402

MAKE_WROTE = "NOT CHECKED: ticket 9: no verdict for the head\nwrote 2 tickets to /x/qa-facts.json\n"
SCOPE_DONE = "added scope to 2 tickets in /x/qa-facts.json\nNOT CHECKED: ticket 9: scope: no diff\nqa_scope tickets=3 scoped=2 not_checked=1 written=/x/qa-facts.json\n"


class Batch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sd = os.path.join(self.tmp.name, "state")
        self.runs = os.path.join(self.tmp.name, "runs")
        os.makedirs(self.sd)
        os.makedirs(self.runs)
        self.bodies = os.path.join(self.tmp.name, "bodies.json")
        with open(self.bodies, "w") as f:
            json.dump({}, f)
        with open(os.path.join(self.sd, "qa-facts.json"), "w") as f:      # a dry pass runs steps 2 and 3 only when a facts file exists
            f.write("{}")
        self.calls, self.answers = [], {}

    def runner(self, cmd):
        step = os.path.basename(cmd[1])[:-3]
        self.calls.append(step)
        return self.answers.get(step, (0, "ok line\n"))

    def go(self):
        buf = io.StringIO()
        argv = ["--state-dir", self.sd, "--bodies", self.bodies, "--repo", "/some/checkout", "--runs", self.runs]
        with contextlib.redirect_stderr(io.StringIO()):
            code = W.main(argv, runner=self.runner, now=lambda: datetime.datetime(2026, 12, 7, 10, 0), out=lambda x: print(x, file=buf))
        return code, buf.getvalue()

    def test_ap1_a_not_checked_ticket_does_not_stop_the_batch(self):
        self.answers = {"qa_facts_make": (2, MAKE_WROTE), "qa_scope": (2, SCOPE_DONE)}
        code, text = self.go()
        self.assertEqual(self.calls, ["qa_facts_make", "qa_scope", "qa_tick"])
        self.assertIn("stopped=-", text)
        self.assertIn("NOT CHECKED: ticket 9: no verdict for the head", text)      # the ticket is named, not hidden
        self.assertIn("NOT CHECKED: ticket 9: scope: no diff", text)
        self.assertEqual(code, 0)      # the run exit is qa_tick's, as always

    def test_ap2_a_step_that_did_not_write_still_stops_the_pass(self):
        for text in ("NOT CHECKED: the facts file was not written (OSError)\n", "NOT CHECKED: the KV rows could not be read (X), nothing written\n", "REFUSED: --out is a link\nwrote 1 tickets to x\n",
                     "NOT CHECKED: ticket 9: x\n", "NOT CHECKED: ticket 9: x\nwrote 0 tickets to /x/qa-facts.json\n", "wrote 1 tickets to x\nNOT CHECKED: the facts file was not written (OSError)\n"):
            self.calls.clear()
            self.answers = {"qa_facts_make": (2, text)}
            code, out = self.go()
            self.assertEqual((code, self.calls), (2, ["qa_facts_make"]), text)
            self.assertIn("stopped=qa_facts_make", out)

    def test_ap2b_a_scope_step_with_a_non_ticket_not_checked_stops(self):
        self.answers = {"qa_scope": (2, "added scope to 1 tickets in x\nNOT CHECKED: --facts not written (OSError)\nqa_scope tickets=1 scoped=1 not_checked=1 written=-\n")}
        code, out = self.go()
        self.assertEqual((code, self.calls), (2, ["qa_facts_make", "qa_scope"]))
        self.assertIn("stopped=qa_scope", out)

    def test_ap3_exit_1_and_a_crash_still_stop(self):
        self.answers = {"qa_facts_make": (1, MAKE_WROTE)}
        self.assertEqual(self.go()[0], 2)
        self.assertEqual(self.calls, ["qa_facts_make"])
        self.calls.clear()

        def boom(cmd):
            raise OSError("x")
        buf = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()):
            code = W.main(["--state-dir", self.sd, "--bodies", self.bodies, "--repo", "/c", "--runs", self.runs], runner=boom, now=lambda: datetime.datetime(2026, 12, 7, 10, 0), out=lambda x: print(x, file=buf))
        self.assertEqual(code, 2)
        self.assertIn("stopped=qa_facts_make", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
