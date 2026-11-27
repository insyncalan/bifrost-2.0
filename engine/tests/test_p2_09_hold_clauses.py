"""P2-09 clauses not yet proven: HOLD_SET from every stage, HOLD_RELEASED only from a hold, and the hold's actor and reason kept by the gate.
Run: cd engine && python3 -m unittest tests.test_p2_09_hold_clauses"""
import json
import unittest

from bifrost import decider, engine_gate

RULES = json.loads((decider.ROOT / "rules" / "transitions.json").read_text())
ROWS = {r["id"]: r for r in RULES["rows"]}
STAGES = ROWS["T35"]["from"]


def env(kind, ts, role="owner", **body):
    return {"ticket": "1", "ts": ts, "role": role, "source": "t", "source_id": str(ts), "event": dict(body, kind=kind)}


def start(stage):
    return {"stage": 2, "sub_state": None, "work_state": "active", "head": None, "since": 1, "hold": None, "escalated_to": None,
            "engine": {"state": stage, "work": "active", "done_check_failed": False}}


class HoldRows(unittest.TestCase):
    def test_hold_set_from_every_stage_gives_hold_and_keeps_the_stage(self):
        self.assertEqual(len(STAGES), 8)
        for s in STAGES:
            with self.subTest(stage=s):
                got = decider.decide({"state": s, "work": "active", "done_check_failed": False}, {"type": "HOLD_SET"})
                self.assertTrue(got["ok"], got)
                self.assertEqual((got["row"], got["state"]["state"], got["state"]["work"]), ("T35", s, "hold"))

    def test_hold_released_from_a_hold_in_every_stage_gives_active_and_keeps_the_stage(self):
        for s in STAGES:
            with self.subTest(stage=s):
                got = decider.decide({"state": s, "work": "hold", "done_check_failed": False}, {"type": "HOLD_RELEASED"})
                self.assertTrue(got["ok"], got)
                self.assertEqual((got["row"], got["state"]["state"], got["state"]["work"]), ("T36", s, "active"))

    def test_hold_released_on_a_row_that_is_not_held_is_refused_and_unchanged(self):
        for work in ("active", "escalated"):
            before = {"state": "2", "work": work, "done_check_failed": False}
            with self.subTest(work=work):
                got = decider.decide(before, {"type": "HOLD_RELEASED"})
                self.assertFalse(got["ok"], got)
                self.assertEqual(got["state"], before)


class HoldRecord(unittest.TestCase):
    def test_the_gate_keeps_the_actor_and_reason_of_the_hold(self):
        held = engine_gate.decide(start("2"), env("HOLD_SET", 10, role="lead", reason="waiting for the owner"))
        self.assertEqual(held["work_state"], "hold")
        self.assertEqual((held["hold"]["actor"], held["hold"]["reason"], held["hold"]["since"]), ("lead", "waiting for the owner", 10))

    def test_a_hold_that_is_kept_is_not_rewritten_by_a_later_move_of_another_role(self):
        held = engine_gate.decide(start("2"), env("HOLD_SET", 10, role="lead", reason="r1"))
        later = engine_gate.decide(held, env("HOLD_SET", 11, role="delegate", reason="r2"))      # already held: T35 again
        self.assertEqual((later["hold"]["actor"], later["hold"]["reason"], later["hold"]["since"]), ("lead", "r1", 10))

    def test_release_clears_the_hold_and_the_row_is_active(self):
        held = engine_gate.decide(start("2"), env("HOLD_SET", 10, role="lead", reason="r"))
        rel = engine_gate.decide(held, env("HOLD_RELEASED", 11, role="owner", reason="done waiting"))
        self.assertEqual((rel["work_state"], rel["hold"], rel["stage"]), ("active", None, 2))
