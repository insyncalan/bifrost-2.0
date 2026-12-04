"""W4-2: the Ready assessment is optional and the lint stays (design-v2.0 l.26). The Ready check passes or refuses on the five items alone; no event, field or state waits for an assessment."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from bifrost import db, decide as d, ledger, ready

ROOT = Path(__file__).resolve().parents[2]
FX = Path(__file__).resolve().parent / "fixtures" / "ready"
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())


def body(name):
    return (FX / name).read_text()


def stored(state):
    return {"state": state, "work": "active", "done_check_failed": False}


def env(sid, event, ts):
    return {"ticket": "7", "source": "t", "source_id": sid, "event": event, "actor": "a", "role": "Builder", "ts": ts}


class AssessmentOptional(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.con = db.migrate(db.connect(os.path.join(self.tmp.name, "l.sqlite")))

    def test_lint_passes_on_the_five_items_alone(self):
        self.assertEqual(ready.ready_lint(body("pass_five_ui.md")), (True, 5, []))
        ev = ready.ready_passed_event(body("pass_five_ui.md"))
        self.assertEqual(set(ev), {"type", "body_hash"})

    def test_ready_check_passed_is_accepted_from_backlog_with_no_assessment(self):
        a = d.decide(stored("0"), ready.ready_passed_event(body("pass_five_ui.md")))
        self.assertTrue(a["ok"], a)
        self.assertEqual(a["state"]["state"], "1")
        ledger.submit(self.con, env("c", {"type": "TICKET_CREATED", "body_hash": "a" * 64}, 1), 1, writer="Builder")
        o = ledger.submit(self.con, env("r", ready.ready_passed_event(body("pass_five_ui.md")), 2), 2, writer="Builder")
        self.assertEqual(o["status"], "accepted")

    def test_no_transition_row_waits_for_an_assessment(self):
        rows = [r for r in RULES["rows"] if r["event"] == "READY_CHECK_PASSED"]
        self.assertEqual([r["from"] for r in rows], [["0"], ["1"]])      # T03, and T39 (the stage-1 re-derive)
        self.assertEqual(rows[0]["when"], {})
        self.assertEqual(rows[0]["ctx"], {})
        self.assertFalse([r for r in RULES["rows"] if "ASSESS" in r["event"]])

    def test_an_assessment_event_is_refused_in_backlog_and_ready(self):
        for state in ("0", "1"):
            with self.subTest(state=state):
                self.assertFalse(d.decide(stored(state), {"type": "READY_ASSESSMENT_RESULT"})["ok"])

    def test_a_failing_lint_stays_the_gate(self):
        for name, codes in (("fail_four.md", ["CASES_COUNT"]), ("fail_eleven.md", ["CASES_COUNT"])):
            with self.subTest(name=name):
                ok, _, got = ready.ready_lint(body(name))
                self.assertFalse(ok)
                self.assertEqual(got, codes)

    def test_the_lint_gives_the_same_answer_twice(self):
        self.assertEqual(ready.ready_lint(body("pass_ten.md")), ready.ready_lint(body("pass_ten.md")))
        self.assertEqual(ready.ready_lint(body("pass_ten.md")), (True, 10, []))


if __name__ == "__main__":
    unittest.main()
