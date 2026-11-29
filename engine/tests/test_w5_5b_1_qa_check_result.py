"""W5-5b-1: QA_CHECK_RESULT {check, head, result, run_id, finished_at} is a record-only event of the ticket in Build or QA (row T38): it is appended with its head, result, run id
and finish time, the state does not move, and a result that cannot be told apart or placed (no full-sha head, no run id, unknown check, not from Dum-E) is refused."""
import json
import unittest
from pathlib import Path

from bifrost import db, ledger

HEAD = "a" * 40
RULES = json.loads((Path(__file__).resolve().parents[2] / "rules" / "transitions.json").read_text())


def result(check="ci", head=HEAD, res="pass", run_id="7", at=1700000100, **more):
    ev = {"type": "QA_CHECK_RESULT", "check": check, "head": head, "result": res, "run_id": run_id, "finished_at": at}
    ev.update(more)
    return {k: v for k, v in ev.items() if v != "DROP"}


def env(ev, sid, ts, role="Dum-E", ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": role, "ts": ts}


class QaCheckResult(unittest.TestCase):
    def ticket_in(self, stage_events):
        con = db.migrate(db.connect())
        evs = [{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}] + stage_events
        for i, e in enumerate(evs, 1):
            self.assertEqual(ledger.submit(con, env(e, "s%d" % i, i))["status"], "accepted")
        return con

    def stage(self, con):
        return con.execute("SELECT stage, work_state FROM ticket_state WHERE ticket = 'T1'").fetchone()

    def test_row_t38_records_in_build_and_in_qa_and_leaves_the_state_alone(self):
        rows = [r for r in RULES["rows"] if r["event"] == "QA_CHECK_RESULT"]
        self.assertEqual([(r["id"], r["from"], r["to"]) for r in rows], [("T38", ["2", "3"], "=")])
        con = self.ticket_in([])
        before = tuple(self.stage(con))
        out = ledger.submit(con, env(result(), "q1", 50))
        self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(tuple(self.stage(con)), before)
        row = con.execute("SELECT kind, head, result, run_id, finished_ts, stage, role FROM event_log WHERE kind = 'QA_CHECK_RESULT'").fetchone()
        self.assertEqual(tuple(row), ("QA_CHECK_RESULT", HEAD, "pass", "7", 1700000100, 2, "Dum-E"))
        con2 = self.ticket_in([{"type": "BUILD_EXIT_CHECKED", "result": "pass"}])
        self.assertEqual(self.stage(con2)[0], 3)
        self.assertEqual(ledger.submit(con2, env(result(check="scope"), "q2", 60))["status"], "accepted")
        self.assertEqual(self.stage(con2)[0], 3)

    def test_a_result_that_cannot_be_placed_is_refused_and_nothing_is_appended(self):
        con = self.ticket_in([])
        n = con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        bad = [result(head="DROP"), result(head="abc123"), result(head="A" * 40), result(run_id="DROP"), result(run_id=""), result(at="DROP"), result(at="soon"),
               result(check="mac"), result(check="DROP"), result(res="DROP"), result(res="maybe")]
        for i, ev in enumerate(bad):
            with self.subTest(ev=ev):
                self.assertEqual(ledger.submit(con, env(ev, "b%d" % i, 70 + i))["status"], "rejected")
        self.assertEqual(ledger.submit(con, env(result(), "b99", 99, role="Builder"))["status"], "rejected")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], n)

    def test_the_same_result_twice_is_one_event_and_an_other_stage_is_refused(self):
        con = self.ticket_in([])
        a = ledger.submit(con, env(result(), "dup", 80))
        b = ledger.submit(con, env(result(), "dup", 80))
        self.assertEqual((a["status"], b["status"]), ("accepted", "duplicate"))
        con4 = self.ticket_in([{"type": "BUILD_EXIT_CHECKED", "result": "pass"}, {"type": "QA_PASSED"}])
        self.assertEqual(self.stage(con4)[0], 4)
        self.assertEqual(ledger.submit(con4, env(result(), "late", 90))["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
