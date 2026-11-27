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

    def test_15_two_merge_faileds_the_newest_head_wins(self):
        self.failed(head_sha=H3, pr_files=["a.py"])              # older: fix_files b.py would not be in its PR files, and H3 is not H2
        self.failed(head_sha=H, pr_files=["a.py", "b.py"])       # newest
        self.put("REWORK_FIX_RECORDED", 4, **dict(FACT, fix_files=["b.py"]))
        self.tick_once()
        got = self.submitted()
        self.assertEqual([(e["failed_head"], e["result"], e["reasons"]) for e in got], [(H, "pass", [])])

    def test_16_two_merge_faileds_the_newest_pr_files_win(self):
        self.failed(pr_files=["b.py"])
        self.failed(pr_files=["a.py"])                           # newest: the fix touches b.py, outside
        self.put("REWORK_FIX_RECORDED", 4, **dict(FACT, fix_files=["b.py"]))
        self.tick_once()
        self.assertIn("file not in the PR: b.py", self.submitted()[0]["reasons"])

    def test_17_a_newest_merge_failed_without_head_is_not_checked_even_if_an_older_has_one(self):
        self.failed()
        self.put("MERGE_FAILED", 4, reason="red")
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        said = self.tick_once()
        line = self.lines(said)[0]
        self.assertEqual(self.submitted(), [])
        self.assertEqual(line["exit"], 0)
        self.assertEqual(line["submitted"], 0)
        self.assertEqual(line["said"], "NOT CHECKED: ticket 9 has no MERGE_FAILED with a head: REWORK_FIX_RECORDED not submitted")
        self.assertEqual(len(self.lines(self.tick_once())), 1)    # tried again at the next tick

    def test_18_a_ledger_refusal_is_said_as_not_recorded_with_exit_2(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        gw = self.dume.Gateway(self.path, now=lambda: self.now)   # the event id of the step is already held by other content (IR-3): the append is rejected
        try:
            got = gw.append({"ticket": "9", "seq": gw.last_seq("9") + 1, "source": "rework-submit", "source_id": "9:%s" % H2,
                             "event": {"kind": "REWORK_SUBMITTED", "ticket": "9", "pr": 7, "result": "fail", "reasons": ["x"], "head_sha": H3, "failed_head": H},
                             "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)
        said = self.tick_once()
        line = self.lines(said)[0]
        self.assertEqual(line["exit"], 2)
        self.assertEqual(line["submitted"], 0)
        self.assertTrue(line["said"].startswith("ticket 9: result not recorded: event id "), line["said"])
        self.assertIn("IR-3", line["said"])
        self.assertEqual(said["exit"], 2)
        self.assertEqual([e["head_sha"] for e in self.submitted()], [H3])   # nothing else was written

    def test_19_recorded_fields_are_exactly_the_event_of_the_step(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.tick_once()
        con = self.sweep.open_read_only(self.path)
        try:
            row = con.execute("SELECT ticket, kind, stage, body, seq, actor, ts FROM event_log WHERE kind = 'REWORK_SUBMITTED'").fetchone()
            n = con.execute("SELECT COUNT(*) FROM event_log WHERE ticket = '9'").fetchone()[0]
            ids = [r[0] for r in con.execute("SELECT event_id FROM event_log WHERE kind = 'REWORK_SUBMITTED'")]
        finally:
            con.close()
        self.assertEqual((row[0], row[1], row[2], row[4]), ("9", "REWORK_SUBMITTED", 4, n))
        self.assertEqual((row[5], row[6]), ("dume-bot", self.now))      # the actor, and the tick's clock
        self.assertEqual(json.loads(row[3]), {"kind": "REWORK_SUBMITTED", "ticket": "9", "pr": 7, "result": "pass", "reasons": [], "head_sha": H2, "failed_head": H})
        self.assertEqual(len(ids), 1)

    def test_20_the_same_fixed_head_seen_twice_is_submitted_once(self):
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.put("REWORK_FIX_RECORDED", 4, **dict(FACT, pr=8))   # the same ticket and fixed head again: the first one is the fact, the second is not tried
        said = self.tick_once()
        line = self.lines(said)[0]
        self.assertEqual((line["exit"], line["submitted"], "said" in line), (0, 1, False))
        self.assertEqual([(e["pr"], e["head_sha"]) for e in self.submitted()], [(7, H2)])
        self.assertEqual(self.lines(self.tick_once()), [])       # and the next tick: held by the REWORK_SUBMITTED, no line

    def test_21_gate_stage_5_in_rework_is_not_submitted(self):
        self._not_submitted(stage=5)

    def test_22_a_step_that_meets_its_own_held_event_again_records_and_says_nothing(self):
        """The race: another run wrote the same event (same id, same content) between this run's read and its append. The ledger answers 'duplicate': not counted, not said."""
        from bifrost import rework_submit_step as step
        self.failed()
        self.put("REWORK_FIX_RECORDED", 4, **FACT)
        self.now += 3600
        got = step.rework_submit_step(self.path, self.now)
        self.assertEqual((got["exit"], got["submitted"]), (0, 1))
        real = step._read
        facts, failed, _ = real(self.path)
        step._read = lambda ledger: (facts, failed, set())      # this run read before the other one wrote: nothing held yet
        try:
            again = step.rework_submit_step(self.path, self.now)
        finally:
            step._read = real
        self.assertIsNone(again)
        self.assertEqual(len(self.submitted()), 1)


if __name__ == "__main__":
    unittest.main()
