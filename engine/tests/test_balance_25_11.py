"""25-11 13:01, Jarvis (M21050) on Cap's read of 1692807 (box 2): balance() of a stage 2 state that has no 'builder' raised a KeyError, and the whole count was lost. READING: it is nobody's build, as one whose builder is null."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import scheduler  # noqa: E402


class Balance(unittest.TestCase):
    def test_a_building_row_without_a_builder_key_counts_for_nobody(self):
        bob = {"exists": True, "stage": 2, "builder": {"actor": "bob"}}
        for odd in ({}, {"builder": None}):
            got = scheduler.balance([dict({"exists": True, "stage": 2}, **odd), bob, {"exists": True, "stage": 1}])
            self.assertEqual((got["per_fde"], got["below_target"], got["waiting_in_stage_1"]), ({"bob": 1}, {"bob": 9}, 1), odd)


if __name__ == "__main__":
    unittest.main()
