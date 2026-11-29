"""1791 (G11 R6 + R5): the ticket's named tests. Hours and stop-hour checks reuse test_g11_r6_r5; AP3 and AP6 are checked here."""
import json
import unittest
from pathlib import Path

from tests import test_g11_r6_r5 as g

SWEEP = g.SWEEP
ALL_STAGES = ("0", "1", "2", "3", "4", "4R", "5")


def rungs(stage):
    return [r for r in SWEEP["rungs"] if str(r["stage"]) == stage]


class Hours(g.Table):
    def test_build_has_rungs_at_0_2_4_and_5(self):
        self.assertEqual(g.hours("2"), [0, 2, 4, 5])
        self.test_build_hour_5_is_the_stop_and_only_it()

    def test_qa_and_ready_to_merge_rungs_match_the_table(self):
        self.test_qa_0_2_3()
        self.test_ready_to_merge_0_2_4_6_with_rework_at_2_and_4()

    def test_backlog_and_ready_get_the_compliance_rung_with_no_escalation(self):
        mine = {}
        for s in ("0", "1"):
            rs = [r for r in rungs(s) if isinstance(r["hour"], dict) and r["hour"] == {"every": 1, "from": 0}]
            self.assertEqual(len(rs), 1, s)
            mine[s] = rs[0]
            fail = rs[0]["action"]["fail"]
            self.assertEqual(fail["escalate"], [], s)
            self.assertIsNone(fail["event"], s)
            self.assertEqual(fail["job"], "make_it_compliant", s)
        keys = ("gather", "act", "verify", "action")
        self.assertEqual([mine["0"][k] for k in keys], [mine["1"][k] for k in keys])
        for r in rungs("0") + rungs("1"):
            self.assertEqual(r["action"].get("fail", {}).get("escalate", []), [])

    def test_merged_rungs_are_unchanged(self):
        self.test_merged_unchanged()


class OneSource(g.StopHourFromFile):
    def test_changing_the_file_changes_the_stop_hour(self):
        self.test_stop_hours_constant_is_gone()
        self.test_changing_sweep_json_changes_step()


class Load(unittest.TestCase):
    def test_every_stage_has_a_rung_and_the_file_loads(self):
        self.assertEqual(len(ALL_STAGES), 7)
        for s in ALL_STAGES:
            with self.subTest(stage=s):
                self.assertTrue(rungs(s))
                self.assertIn(s, SWEEP["clocks"])


if __name__ == "__main__":
    unittest.main()
