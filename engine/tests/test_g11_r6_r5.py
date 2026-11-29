"""G11 R6 + R5: sweep.json carries the hours table of 29-11 (O7), and build_progress takes its stop hour from that file (no STOP_HOURS)."""
import json
import tempfile
import unittest
from pathlib import Path

from bifrost import build_progress as bp

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "engine" / "rules" / "sweep.json"
SWEEP = json.loads(PATH.read_text())
STAGES = ("0", "1", "2", "3", "4", "4R", "5")


def hours(stage, sweep=SWEEP):
    out = []
    for r in sweep["rungs"]:
        if str(r["stage"]) == stage:
            h = r["hour"]
            out.append(h if isinstance(h, int) else tuple(sorted(h.items())))
    return sorted(out, key=str)


class Table(unittest.TestCase):
    def test_every_stage_has_a_rung_and_a_clock(self):
        for s in STAGES:
            with self.subTest(stage=s):
                self.assertTrue(hours(s))
                self.assertIn(s, SWEEP["clocks"])

    def test_build_0_1_2_4_5(self):
        self.assertEqual(hours("2"), [0, 1, 2, 4, 5])

    def test_build_hour_5_is_the_stop_and_only_it(self):
        build = {r["hour"]: r for r in SWEEP["rungs"] if r["stage"] == 2}
        fail = build[5]["action"]["fail"]
        self.assertEqual((fail["event"], fail["escalate"], fail.get("ends")), ("BUILD_STOPPED", ["Jarvis", "Wanda"], True))
        for h in (0, 2, 4):
            self.assertNotIn("ends", json.dumps(build[h]))

    def test_qa_0_2_3(self):
        self.assertEqual(hours("3"), [0, 2, 3])

    def test_ready_to_merge_0_2_4_6_with_rework_at_2_and_4(self):
        self.assertEqual(hours("4"), [0, 2, 4, 6])
        self.assertEqual(hours("4R"), [2, 4])

    def test_merged_unchanged(self):
        self.assertEqual(hours("5"), [(("every", 1), ("from", 1)), 0])

    def test_the_keys_live_and_skip_are_kept(self):
        self.assertEqual(SWEEP["live"], ["Jarvis"])
        self.assertEqual(SWEEP["skip"], ["closed_by_hand"])


class StopHourFromFile(unittest.TestCase):
    def test_stop_hours_constant_is_gone(self):
        self.assertFalse(hasattr(bp, "STOP_HOURS"))

    def test_stop_hour_is_5_from_the_file(self):
        self.assertEqual(bp.stop_hour(), 5)
        self.assertEqual(bp.step(4, [0, 1], 1)["action"], "keep")
        self.assertEqual(bp.step(5, [0, 1], 1)["action"], "stop")

    def test_changing_sweep_json_changes_step(self):
        moved = json.loads(json.dumps(SWEEP))
        for r in moved["rungs"]:
            if r["stage"] == 2 and r["hour"] == 5:
                r["hour"] = 3
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sweep.json"
            p.write_text(json.dumps(moved))
            old = bp.SWEEP_PATH
            bp.SWEEP_PATH = p
            try:
                self.assertEqual(bp.stop_hour(), 3)
                self.assertEqual(bp.step(3, [0, 1], 1)["action"], "stop")
            finally:
                bp.SWEEP_PATH = old
        self.assertEqual(bp.step(3, [0, 1], 1)["action"], "keep")


if __name__ == "__main__":
    unittest.main()
