"""replay.py follows design v2.0 numbering: 4 Ready to Merge and above is never set from a to_state; stage 3 still is."""
import unittest

from bifrost import replay


class HeldFrom(unittest.TestCase):
    def row(self, to_state):
        return replay.apply_to_row(None, "T1", {"kind": "MOVE"}, 10, to_state)

    def test_ready_to_merge_merged_and_released_are_held_but_qa_is_taken(self):
        self.assertEqual(replay.STAGE_OF["S6"], 6)
        self.assertNotIn("S7", replay.STAGE_OF)
        for st in ("S4", "S5", "S6"):
            r = self.row(st)
            self.assertEqual(r["stage"], 0, st)
            self.assertIn("held below 4", r["blocked_by"], st)
        r = self.row("S3")
        self.assertEqual((r["stage"], r["blocked_by"]), (3, None))


if __name__ == "__main__":
    unittest.main()
