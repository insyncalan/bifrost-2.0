"""P2-09 pin: the three work-states (active, hold, escalated) and the two rows that set escalated. Pins today's files; no decider change.
Run: cd engine && python3 -m unittest tests.test_p2_09_work_state"""
import json
import sqlite3
import unittest

from bifrost import common, db, decider, engine_gate

RULES = json.loads((decider.ROOT / "rules" / "transitions.json").read_text())
WORK_STATES = {"active", "hold", "escalated"}
ESCALATING = {"BUILD_ROUND_LIMIT_HIT", "BODY_CHANGED_IN_FLIGHT"}


def escalating_rows():
    return [r for r in RULES["rows"] if (r.get("effect") or {}).get("work") == "escalated"]


def state_for(row):
    return {"state": row["from"][0], "work": "active", "done_check_failed": False}


class WorkStates(unittest.TestCase):
    def test_every_work_value_in_the_rules_is_one_of_the_three(self):
        seen = {(r.get("effect") or {}).get("work") for r in RULES["rows"]} - {None}
        self.assertTrue(seen <= WORK_STATES, seen)
        self.assertIn("escalated", seen)

    def test_the_ledger_table_takes_only_the_three(self):
        con = db.connect()
        db.migrate(con)
        ins = "INSERT INTO ticket_state (ticket, seq, stage, work_state, state, since) VALUES (?, 1, 2, ?, '{}', 1)"
        for n, ws in enumerate(sorted(WORK_STATES)):
            con.execute(ins, (f"T{n}", ws))
        for bad in ("queued", "waiting_on", "stalled", "done_pending_check", "Active", ""):
            with self.subTest(bad=bad), self.assertRaises(sqlite3.IntegrityError):
                con.execute(ins, ("TX", bad))

    def test_work_state_of_reads_what_is_stored_and_only_defaults_a_missing_one(self):
        for ws in WORK_STATES:
            self.assertEqual(common.work_state_of({"work_state": ws}), ws)
        self.assertEqual(common.work_state_of({}), "queued")
        self.assertEqual(common.work_state_of({"held": {"by": "x"}}), "hold")

    def test_columns_reads_work_from_the_engine_state_and_defaults_to_active(self):
        for ws in WORK_STATES:
            self.assertEqual(engine_gate.columns({"state": "2", "work": ws})[2], ws)
        self.assertEqual(engine_gate.columns({"state": "2"})[2], "active")


class EscalatedRows(unittest.TestCase):
    def test_exactly_these_events_set_escalated(self):
        self.assertEqual({r["event"] for r in escalating_rows()}, ESCALATING)

    def test_decide_leaves_work_escalated_and_names_who_it_goes_to(self):
        for row in escalating_rows():
            with self.subTest(event=row["event"]):
                got = decider.decide(state_for(row), {"type": row["event"]})
                self.assertTrue(got["ok"], got)
                self.assertEqual(got["state"]["work"], "escalated")
                self.assertEqual(got["effects"]["to"], row["effect"]["to"])

    def test_the_gate_keeps_escalated_to_across_a_later_move_that_names_none(self):
        row = next(r for r in escalating_rows() if r["event"] == "BUILD_ROUND_LIMIT_HIT")
        env = {"ticket": "1", "ts": 10, "role": "Cap", "source": "t", "source_id": "1", "event": {"kind": "BUILD_ROUND_LIMIT_HIT"}}
        st = {"stage": 2, "sub_state": None, "work_state": "active", "head": None, "since": 1, "hold": None, "escalated_to": None,
              "engine": state_for(row)}
        first = engine_gate.decide(st, env)
        self.assertEqual((first["work_state"], first["escalated_to"]), ("escalated", row["effect"]["to"]))
        later = engine_gate.decide(first, dict(env, ts=11, source_id="2", role="Jarvis", event={"kind": "BUILD_REASSIGNED"}))      # T08: stays in 2, names no one (P2-18a-2: only the delegate role signs it)
        self.assertEqual((later["work_state"], later["escalated_to"]), ("escalated", row["effect"]["to"]))


class FeatureChangeNeeded(unittest.TestCase):
    """T23 is the only FEATURE_CHANGE_NEEDED row: from 4R, no when, no ctx, effect work=hold."""
    EVENT = {"type": "FEATURE_CHANGE_NEEDED"}

    def test_from_4R_decide_sets_work_hold(self):
        got = decider.decide({"state": "4R", "work": "active", "done_check_failed": False}, self.EVENT)
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["row"], got["effects"]["work"], got["state"]["work"], got["state"]["state"]), ("T23", "hold", "hold", "4R"))

    def test_where_no_row_matches_the_work_stays_active(self):
        before = {"state": "2", "work": "active", "done_check_failed": False}
        got = decider.decide(before, self.EVENT)
        self.assertFalse(got["ok"], got)
        self.assertEqual(got["state"]["work"], "active")
        self.assertEqual(got["state"], before)

    def test_with_no_condition_in_the_state_the_row_still_gives_hold(self):
        got = decider.decide({"state": "4R"}, self.EVENT)       # no work, no flags: the row has no when/ctx to need them
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["row"], got["state"]["work"]), ("T23", "hold"))
