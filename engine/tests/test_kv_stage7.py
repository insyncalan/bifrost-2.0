"""Stage 7 and 8 in the stage map: Merged = KV 7 (engine 5), Released = KV 8 (engine 6); the collector's move(row, 7) was refused as 'not in the stage map'. Pure plan_move / plan on row dicts."""
import unittest

from bifrost import kv_ledger


class Stage7(unittest.TestCase):
    def test_the_merged_and_released_steps_map_by_number_and_by_name(self):
        for step, kv in ((5, 7), ("5", 7), (7, 7), ("7", 7), ("merged", 7), ("Merged", 7), (6, 8), (8, 8), ("8", 8), ("released", 8)):
            self.assertEqual(kv_ledger.KVLedger.plan(step), (kv, None), step)

    def test_the_other_steps_are_unchanged_and_nine_is_still_refused(self):
        self.assertEqual(kv_ledger.KVLedger.plan(3), (3, "qa"))
        self.assertEqual(kv_ledger.KVLedger.plan(4), (6, "ready_to_merge"))
        for bad in (9, "9", "x", "mergedd", 10):
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.KVLedger.plan(bad)

    def test_a_row_at_building_moves_to_kv_7_and_the_other_fields_stay(self):
        row = {"row": 1702, "stage": 2, "stage_numbering": 2, "pr": 2681, "title": "t", "sub_state": "qa"}
        r = kv_ledger.plan_move(row, "1702", 7)
        self.assertEqual((r["frm"], r["to"], r["changed"]), (2, 5, True))
        self.assertEqual(r["new"], {"row": 1702, "stage": 5, "stage_numbering": 2, "pr": 2681, "title": "t"})      # sub_state cleared, the rest kept
        self.assertEqual(row["stage"], 2)       # the input is not changed

    def test_a_row_already_at_kv_7_is_a_no_op(self):
        r = kv_ledger.plan_move({"stage": 5, "stage_numbering": 2}, "1", 7)
        self.assertEqual((r["changed"], r["new"]), (False, None))

    def test_released_after_merged_and_a_missing_row_is_not_checked(self):
        self.assertEqual(kv_ledger.plan_move({"stage": 5, "stage_numbering": 2}, "1", "released")["to"], 6)
        with self.assertRaises(kv_ledger.NotChecked):
            kv_ledger.plan_move(None, "9", 7)


if __name__ == "__main__":
    unittest.main()
