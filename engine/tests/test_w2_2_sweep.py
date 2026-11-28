"""W2-2: engine/rules/sweep.json is one 4-hour rule per stage. One test per row, generated from the file, plus what must not be in it."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SWEEP = json.loads((ROOT / "engine" / "rules" / "sweep.json").read_text())
TRANS = json.loads((ROOT / "rules" / "transitions.json").read_text())
EVENTS = {r["event"] for r in TRANS["rows"]}
FIELDS = {"stage", "hour", "gather", "act", "verify", "action"}
ROLES = {"Jarvis", "Wanda"}


class Sweep(unittest.TestCase):
    def test_every_row_is_well_formed(self):
        for i, r in enumerate(SWEEP["rungs"]):
            with self.subTest(row=i, stage=r["stage"], hour=r["hour"]):
                self.assertEqual(set(r), FIELDS)
                self.assertIn(str(r["stage"]), SWEEP["clocks"])
                h = r["hour"]
                self.assertTrue(isinstance(h, int) or (set(h) == {"every", "from"} and h["every"] > 0))
                for out in r["action"].values():
                    if isinstance(out, dict):
                        self.assertTrue(out["event"] is None or out["event"] in EVENTS, out)
                        self.assertTrue(set(out["escalate"]) <= ROLES)

    def test_each_working_stage_has_its_4_hour_rule(self):
        for stage in (0, 2, 3, 4):
            with self.subTest(stage=stage):
                self.assertEqual(sum(1 for r in SWEEP["rungs"] if r["stage"] == stage and r["hour"] == 4), 1)

    def test_a_stuck_build_stops_at_4_hours_with_no_reassign_and_no_8_hour_stop(self):
        build = [r for r in SWEEP["rungs"] if r["stage"] == 2]
        self.assertEqual(next(r for r in build if r["hour"] == 4)["action"]["fail"]["event"], "BUILD_STOPPED")
        text = json.dumps(SWEEP)
        for gone in ("BUILD_REASSIGNED", "hard_8h", "QA_CHECK_RERUN_DUE", "QA_CHECK_START_DUE", "ready_work"):
            self.assertNotIn(gone, text)

    def test_a_ticket_closed_by_hand_is_skipped_by_every_rung(self):
        """W2-2b: the list is drift.closed_by_hand(); the sweep skips those tickets whatever their stage clock says."""
        self.assertEqual(SWEEP["skip"], ["closed_by_hand"])
        import inspect
        from bifrost import drift
        self.assertEqual(list(inspect.signature(drift.closed_by_hand).parameters)[:2], ["con", "records"])

    def test_row_count_is_about_eight(self):
        self.assertLessEqual(len(SWEEP["rungs"]), 8)


if __name__ == "__main__":
    unittest.main()
