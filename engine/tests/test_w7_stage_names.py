"""STAGE_NAMES come from rules/transitions.json: stage 6 reads 'Released' and stage 5 'Merged' (the old 24-11 table said 6 Merged, 7 Released)."""
import json
import unittest
from pathlib import Path

from bifrost import common

# the old 24-11 names (6 Merged, 7 Released) are named in the docstring only: old board names are read on purpose elsewhere (seed_stage.DIRECT), and common.STAGE_NAMES takes none of them


class StageNames(unittest.TestCase):
    def test_stage_6_reads_released_and_every_stage_matches_the_one_list(self):
        states = json.loads((Path(__file__).resolve().parent.parent.parent / "rules" / "transitions.json").read_text())["states"]
        self.assertEqual(common.STAGE_NAMES[6], "Released")
        self.assertEqual(common.STAGE_NAMES[5], "Merged")
        self.assertNotIn(7, common.STAGE_NAMES)
        self.assertEqual({k: f"{k} {v}" for k, v in common.STAGE_NAMES.items()}, {int(k): v for k, v in states.items() if k.isdigit()})
        self.assertTrue(common.work_text({"stage": 6, "work_state": "active"}).startswith("6 Released"))
        self.assertTrue(common.work_text({"stage": 7, "work_state": "active"}).startswith("7 no such stage"))


if __name__ == "__main__":
    unittest.main()
