"""R1 / C1: intake_check is a sweep gather name for stage 0 and 1. gather() gives one ticket's intake flags and not-checked facts; clean() is the verdict (never a pass on a fact that was not read).
Rows are written straight into the ledger tables so the test needs no node."""
import json
import unittest
from pathlib import Path

from bifrost import db, intake_check, ready, sweep_runner

FIX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FIX / "pass_five_ui.md").read_text()
H = ready.five_items_hash(GOOD)
SWEEP = json.loads((Path(__file__).resolve().parent.parent / "rules" / "sweep.json").read_text())


def put(con, t, stage, h=H, seq=1):
    ev = {"type": "READY_CHECK_PASSED"}
    if h:
        ev["body_hash"] = h
    con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, content_sha, writer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (t, seq, "gh:r" + t, "gh", "r" + t, "READY_CHECK_PASSED", json.dumps(ev), 1, "dume", "Dum-E", 2, "x", "x", "Dum-E"))
    con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?,?,?,?,?,?,?)",
                (t, seq, stage, None, "active", json.dumps({"state": str(stage), "work": "active", "done_check_failed": False}), 2))
    con.commit()


def board(t, raw, st="open"):
    return {"tickets": {t: {"project_fields": {"Status": {"raw": raw}}, "issue_state": st}}}


class Gather(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        put(self.con, "10", 1)
        put(self.con, "11", 1, h=None)
        put(self.con, "12", 1)

    def test_compliant_ticket_is_clean(self):
        d = intake_check.gather(self.con, "10", {"10": GOOD}, board("10", "1 Ready for Build"))
        self.assertEqual(d, {"flags": [], "not_checked": []})
        self.assertIs(intake_check.clean(d), True)

    def test_stub_body_is_flagged_b(self):
        d = intake_check.gather(self.con, "10", {"10": "stub"}, board("10", "1 Ready for Build"))
        self.assertEqual([f["flag"] for f in d["flags"]], ["b"])
        self.assertIs(intake_check.clean(d), False)

    def test_ready_event_without_hash_is_flagged_a(self):
        d = intake_check.gather(self.con, "11", {"11": GOOD}, board("11", "1 Ready for Build"))
        self.assertEqual([f["flag"] for f in d["flags"]], ["a"])
        self.assertIs(intake_check.clean(d), False)

    def test_only_this_tickets_flags(self):
        d = intake_check.gather(self.con, "12", {"10": "stub", "12": GOOD}, {"tickets": {**board("10", "0 Backlog")["tickets"], **board("12", "1 Ready for Build")["tickets"]}})
        self.assertEqual(d, {"flags": [], "not_checked": []})

    def test_stage_mismatch_with_the_board_is_flagged_c(self):
        d = intake_check.gather(self.con, "10", {"10": GOOD}, board("10", "2 Build"))
        self.assertEqual([f["flag"] for f in d["flags"]], ["c"])

    def test_no_bodies_or_board_is_not_checked_never_clean(self):
        d = intake_check.gather(self.con, "10", None, None)
        self.assertEqual(len(d["not_checked"]), 2)
        self.assertIsNone(intake_check.clean(d))

    def test_a_ticket_missing_from_the_inputs_is_not_checked(self):
        d = intake_check.gather(self.con, "10", {}, {"tickets": {}})
        self.assertEqual(len(d["not_checked"]), 2)
        self.assertIsNone(intake_check.clean(d))

    def test_a_ticket_not_in_the_ledger_is_not_read(self):
        self.assertIsNone(intake_check.gather(self.con, "999", {}, {"tickets": {}}))
        self.assertIsNone(intake_check.clean(None))

    def test_ticket_id_is_matched_whole(self):
        # "1" must not pick up the not-checked line of ticket "10"
        d = intake_check.gather(self.con, "10", {}, board("10", "1 Ready for Build"))
        self.assertEqual(len(d["not_checked"]), 1)
        put(self.con, "1", 1)
        d1 = intake_check.gather(self.con, "1", {"1": GOOD}, board("1", "1 Ready for Build"))
        self.assertEqual(d1["not_checked"], [])


class Wiring(unittest.TestCase):
    def test_sweep_json_stage_0_and_1_use_the_intake_gather_and_verdict(self):
        rs = [r for r in SWEEP["rungs"] if r["stage"] in (0, 1)]
        self.assertEqual(len(rs), 2)
        for r in rs:
            self.assertEqual((r["gather"], r["verify"]), ("intake_check", "intake_clean"))
            self.assertEqual(r["action"]["fail"]["job"], "make_it_compliant")

    def test_sweep_runner_gives_the_job_entry_for_a_failing_ticket(self):
        con = db.migrate(db.connect())
        put(con, "10", 1)
        bodies = {"10": "stub"}
        brd = board("10", "1 Ready for Build")
        gather = lambda name, t: intake_check.gather(con, t, bodies, brd) if name == "intake_check" else None
        verify = lambda name, t, data: intake_check.clean(data) if name == "intake_clean" else None
        rep = sweep_runner.run({"10": {"stage": 1, "events": [{"event": "READY_CHECK_PASSED", "ts": 0}], "entered": 0}}, 100, gather, verify)
        self.assertEqual(len(rep["items"]), 1)
        self.assertEqual(rep["items"][0]["result"], "fail")
        self.assertEqual(rep["items"][0]["would"][0]["fail"]["job"], "make_it_compliant")
        self.assertEqual(rep["not_checked"], [])


if __name__ == "__main__":
    unittest.main()
