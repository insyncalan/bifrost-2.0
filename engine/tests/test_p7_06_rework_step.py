"""P7-06 caller: the tick step 'rework submit'. A REWORK_FIX_RECORDED event (written by the collector: ticket, pr, fixed_head, fix_files, proofs, read_head; failed_head and pr_files may be left out) goes
through rework.submit_on_head and the result is one REWORK_SUBMITTED event, once per (ticket, fixed_head). failed_head and pr_files are read from the ticket's MERGE_FAILED event.
Offline: a temp ledger, no gh. Run: cd engine && python3 -m unittest tests.test_p7_06_rework_step"""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

T0 = 1795000000
H, H2, H3 = "b" * 40, "c" * 40, "d" * 40
STEP = "rework submit"
FACT = {"pr": 7, "fixed_head": H2, "fix_files": ["a.py"], "proofs": {"honesty": H2, "named_tests": H2, "affected_tests": H2}, "read_head": H2}


class ReworkSubmitStep(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, sweep, tick
        self.dume, self.sweep, self.tick = dume, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p7-06-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        self.now = T0
        self.put("TICKET_CREATED", 0)
        self.state()                                             # the default: work active, stage 4, Rework (4R)

    def put(self, kind, stage, ticket="9", **body):
        self.now += 1
        gw = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            got = gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.now), "event": dict(body, kind=kind, ticket=ticket),
                             "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def state(self, stage=4, sub="rework", work="active"):
        """Set the ticket_state row of ticket 9 (work_state, stage, sub_state); the stored JSON follows."""
        con = sqlite3.connect(self.path)
        try:
            r = con.execute("SELECT state FROM ticket_state WHERE ticket = '9'").fetchone()
            st = dict(json.loads(r[0]), stage=stage, sub_state=sub, work_state=work)
            con.execute("UPDATE ticket_state SET stage = ?, sub_state = ?, work_state = ?, state = ? WHERE ticket = '9'", (stage, sub, work, json.dumps(st)))
            con.commit()
        finally:
            con.close()

    def failed(self, **kw):
        self.put("MERGE_FAILED", 4, **dict({"head_sha": H, "reason": "red", "pr_files": ["a.py", "b.py"]}, **kw))

    def tick_once(self):
        self.now += 3600
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", os.path.join(self.dir.name, "bundles")])
        return json.loads(out.getvalue().strip().splitlines()[-1])

    def submitted(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [json.loads(b) for (b,) in con.execute("SELECT body FROM event_log WHERE kind = 'REWORK_SUBMITTED' ORDER BY id")]
        finally:
            con.close()

    def lines(self, said):
        return [s for s in said["steps"] if s["step"] == STEP]

    def test_1_complete_facts_submit_and_record_a_pass(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        said = self.tick_once()
        got = self.submitted()
        self.assertEqual([(e["result"], e["reasons"], e["head_sha"]) for e in got], [("pass", [], H2)])
        self.assertEqual(len(self.lines(said)), 1)
        self.assertEqual(self.lines(said)[0]["exit"], 0)

    def test_2_a_proof_on_another_head_is_a_recorded_fail(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **dict(FACT, proofs=dict(FACT["proofs"], named_tests=H)))
        self.tick_once()
        got = self.submitted()
        self.assertEqual([e["result"] for e in got], ["fail"])
        self.assertIn("named_tests not on the fixed head", got[0]["reasons"])

    def test_3_a_second_tick_adds_nothing_and_leaves_no_line(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.tick_once()
        said = self.tick_once()
        self.assertEqual(len(self.submitted()), 1)
        self.assertEqual(self.lines(said), [])

    def test_4_failed_head_and_pr_files_come_from_merge_failed(self):
        self.failed(pr_files=["a.py"])                           # the fix touches b.py: outside the PR files of MERGE_FAILED
        self.put("REWORK_FIX_RECORDED", 4, **dict(FACT, fix_files=["b.py"]))
        self.tick_once()
        self.assertIn("file not in the PR: b.py", self.submitted()[0]["reasons"])

    def test_5_a_fixed_head_equal_to_the_failed_head_is_no_new_commit(self):
        self.failed(head_sha=H2)
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.tick_once()
        self.assertIn("no new commit on the PR", self.submitted()[0]["reasons"])

    def test_6_no_fix_fact_no_event_and_no_line(self):
        self.failed()
        said = self.tick_once()
        self.assertEqual((self.submitted(), self.lines(said)), ([], []))

    def test_7_a_fix_fact_without_a_merge_failed_is_not_checked_and_records_nothing(self):
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        said = self.tick_once()
        self.assertEqual(self.submitted(), [])
        self.assertIn("NOT CHECKED", self.lines(said)[0]["said"])

    def test_8_a_new_fixed_head_is_a_new_submit(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.tick_once()
        self.put("REWORK_FIX_RECORDED", 4, **dict(FACT, fixed_head=H3, read_head=H3, proofs={k: H3 for k in FACT["proofs"]}))
        self.tick_once()
        self.assertEqual([e["head_sha"] for e in self.submitted()], [H2, H3])

    def _not_submitted(self, **state):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.state(**state)
        said = self.tick_once()
        self.assertEqual((self.submitted(), self.lines(said)), ([], []))

    def test_9_gate_active_stage_4_rework_submits(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.state(4, "rework", "active")
        self.tick_once()
        self.assertEqual(len(self.submitted()), 1)

    def test_10_gate_a_held_ticket_is_not_submitted(self):
        self._not_submitted(work="hold")

    def test_11_gate_an_escalated_ticket_is_not_submitted(self):
        self._not_submitted(work="escalated")

    def test_12_gate_stage_3_is_not_submitted(self):
        self._not_submitted(stage=3)

    def test_13_gate_stage_4_not_in_rework_is_not_submitted(self):
        self._not_submitted(sub=None)

    def test_14_gate_no_ticket_state_row_is_not_submitted(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        con = sqlite3.connect(self.path)
        con.execute("DELETE FROM ticket_state WHERE ticket = '9'")
        con.commit()
        con.close()
        said = self.tick_once()
        self.assertEqual((self.submitted(), self.lines(said)), ([], []))


if __name__ == "__main__":
    unittest.main()
