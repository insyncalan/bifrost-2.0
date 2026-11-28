"""P2-18a-10 (tests first): the DRIFT_DETECTED reopen, the Merged 4/8/12 levels, the stall chase and the snapshot fields.
Each class is one thing the row names. The row's TestReturnGrace is dropped (ruling 15:52: the 24 h build-stop grace is gone, any second BUILD_STOPPED goes to Backlog; mapping line 25): only TestSecondStopGoesToBacklog pins it. Rulings applied: nothing sends DRIFT_DETECTED today (drift.py and drift_job.py only emit BOARD_SET and ALERT), so the row cases
go through decider.decide and one case goes through engine_gate.decide (it takes any kind the transition list names); ruling 15:44: any second BUILD_STOPPED goes to Backlog with no window (TestSecondStopGoesToBacklog, a pin); TestReturnGrace tests the 24 h grace of the scheduler's own return (STAGE_RETURN); TestSnapshotFields: the field list is exact as the row names it (pr, builder, merged,
tag, body_hash, loops, flags, held, evidence times), waiting_on, pinned and build_logs are not in this row, the field names are this test's own shape. Run: cd engine && python3 -m unittest tests.test_p2_18a_timers_reopen"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from bifrost import decider, drift, drift_job, dume, engine_gate  # noqa: E402
from tests import test_p3_sweep as p3  # noqa: E402

T0, H = p3.T0, p3.H
RULES = json.loads((ENGINE.parent / "rules" / "transitions.json").read_text(encoding="utf-8"))


def at(stage, **more):
    return dict({"state": stage, "work": "active", "done_check_failed": False}, **more)


class TestDriftReopen(unittest.TestCase):
    def test_a_drifted_merge_reopens_to_build(self):
        rows = [r for r in RULES["rows"] if r["event"] == "DRIFT_DETECTED"]
        self.assertTrue(rows, "rules/transitions.json has no row on a DRIFT_DETECTED event")
        got = decider.decide(at("5"), {"type": "DRIFT_DETECTED", "actor": "Engine"})
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["state"]["state"], "2")

    def test_a_clean_merge_sends_no_reopen_event(self):
        d = tempfile.TemporaryDirectory(prefix="wp10-")
        self.addCleanup(d.cleanup)
        gw = dume.Gateway(os.path.join(d.name, "l.db"), now=lambda: T0)
        self.addCleanup(gw.close)
        for seq, (kind, stage) in enumerate([("TICKET_CREATED", 0), ("MERGED", 5)], 1):
            gw.append({"ticket": "1712", "seq": seq, "source": "engine", "source_id": f"1712-{seq}", "event": {"kind": kind}, "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": T0})

        class Clean:
            def board(self):
                return {"1712": {"status": drift.STATUS["5"], "release": None}}

            def github_facts(self, since):
                return []
        out = []
        drift_job.run_hour(Clean(), gw, os.path.join(d.name, "drift.jsonl"), T0 + H, out.append)
        self.assertEqual([o for o in out if o.get("kind") == "DRIFT_DETECTED" or (o.get("event") or {}).get("kind") == "DRIFT_DETECTED"], [])

    def test_the_gate_reopens_a_drifted_merge_to_build(self):
        """Same row through engine_gate.decide (the gate takes any event kind the transition list names): a ticket at stage 5 goes to stage 2."""
        stored = {"stage": 5, "sub_state": None, "work_state": "active", "head": None, "since": T0, "hold": None, "escalated_to": None, "engine": at("5")}
        after = engine_gate.decide(stored, {"ticket": "1712", "event": {"kind": "DRIFT_DETECTED"}, "ts": T0 + 5, "role": "Engine", "source": "engine", "source_id": "x"})
        self.assertEqual((after["stage"], after["engine"]["state"]), (2, "2"))


def merged_hours(case, rules=None, upto=14):
    """The hours at which a Merged ticket (done-check passing, never left out of a cut) is escalated."""
    case.build()
    case.put("1800", "MERGED", T0, 5, done_check="pass")
    hours = set()
    for h in range(0, upto):
        for e in case.run_sweep(h, rules=rules):
            if e["event"]["kind"] == "ESCALATED":
                hours.add(e["event"]["hour"])
    return hours


class TestMergedLevels(p3.Case):
    def test_4_8_and_12_hour_rungs_are_read_from_sweep_json(self):
        shipped = json.loads((ENGINE / "rules" / "sweep.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(r["hour"] for r in shipped["rungs"] if r["stage"] == 5 and isinstance(r["hour"], int) and r["hour"] >= 4), [4, 8, 12],
                         "engine/rules/sweep.json stage 5 has no 4, 8 and 12 hour rungs")
        self.assertEqual(merged_hours(self), {4, 8, 12})

    def test_changing_the_file_changes_the_hour(self):
        def move(rules):
            for r in rules["rungs"]:
                if r["stage"] == 5 and r["hour"] in (4, 8, 12):
                    r["hour"] = {4: 3, 8: 6, 12: 9}[r["hour"]]
        moved = self.sweep.load(p3.rules_copy(self.dir.name, move))
        self.assertEqual(merged_hours(self, rules=moved), {3, 6, 9})


class TestSecondStopGoesToBacklog(p3.Case):
    def test_any_second_build_stop_goes_to_state_0(self):
        """Pin (green by design, sweep.py:235-237, Design L109): a second BUILD_STOPPED of the ticket is stop 'second' (T11, to 0), with no time window."""
        self.put("1800", "TICKET_CREATED", T0 - 60 * H, 0)
        self.put("1800", "BRANCH_CREATED", T0 - 59 * H, 2, branch="t-1800", base="a" * 40)
        self.put("1800", "BUILD_STOPPED", T0 - 10 * H, 1, stop="first")
        self.put("1800", "BRANCH_CREATED", T0, 2, branch="t-1800", base="a" * 40)
        self.measures[("1800", "build_progress")] = {"branch_exists": True, "tests_passing": 0, "commits": 0, "lines_changed": 0, "last_commit_ts": T0}
        stops = []
        for h in (0, 2, 4):
            stops += [e for e in self.run_sweep(h) if e["event"]["kind"] == "BUILD_STOPPED"]
        self.assertEqual([e["event"]["stop"] for e in stops], ["second"])


class TestStallChase(p3.Case):
    def test_a_quiet_build_row_is_chased_once_per_quiet_time_and_a_held_row_is_not(self):
        self.build("1800")
        self.build("1801")
        self.put("1801", "HOLD_SET", T0, reason="waiting", actor="agent-1")
        chases = {"1800": 0, "1801": 0}
        for h in (0, 1, 2, 3):
            for e in self.run_sweep(h):
                if e["event"]["kind"] == "CHASE":
                    chases[e["ticket"]] += 1
        self.assertEqual(chases, {"1800": 1, "1801": 0})


FIELDS = {"pr": 412, "builder": "builder-a", "merged": False, "tag": "v1.4", "body_hash": "b" * 40, "loops": {"build": 1}, "flags": ["stuck_level_1"], "held": {"by": "agent-1", "since": T0},
          "evidence": {"build": T0, "qa": T0 + 60}}


class TestSnapshotFields(unittest.TestCase):
    def test_each_field_survives_a_decide(self):
        got = decider.decide(at("3", **FIELDS), {"type": "HEAD_CHANGED"})
        self.assertTrue(got["ok"], got)
        for k, v in FIELDS.items():
            with self.subTest(field=k):
                self.assertEqual(got["state"].get(k), v)

    def test_each_field_survives_a_replay(self):
        got = decider.decide_batch(at("3", **FIELDS), [{"type": "HEAD_CHANGED"}, {"type": "QA_PASSED"}])
        self.assertEqual([r["ok"] for r in got["results"]], [True, True])
        for k, v in FIELDS.items():
            with self.subTest(field=k):
                self.assertEqual(got["state"].get(k), v)

    def test_the_gate_keeps_the_fields_in_the_stored_engine_state(self):
        stored = {"stage": 3, "sub_state": None, "work_state": "active", "head": None, "since": T0, "hold": None, "escalated_to": None, "engine": at("3", **FIELDS)}
        after = engine_gate.decide(stored, {"ticket": "1800", "event": {"kind": "HEAD_CHANGED"}, "ts": T0 + 5, "role": "Engine", "source": "engine", "source_id": "x"})
        for k, v in FIELDS.items():
            with self.subTest(field=k):
                self.assertEqual(after["engine"].get(k), v)


if __name__ == "__main__":
    unittest.main()
