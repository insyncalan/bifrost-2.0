"""Row 1878 step 6b (AP8): the callers of the refusal. engine_view / plan_for_row refuse a row without stage_numbering 2 and a stage 7 or 8; the intake writes stage_numbering 2; the pure callers that used to read an outside row as 'not checked' still do (no traceback); tools/stage_renumber.py reads the OLD rows itself. Pure rows, nothing live."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "live_kv"))
from bifrost import back_move, kv_intake, kv_ledger, kv_pickup_plan, live_gates  # noqa: E402
import live_kv_check  # noqa: E402
import pickup_queue  # noqa: E402
import stage_renumber  # noqa: E402

NC = kv_ledger.NotChecked


class Refuse(unittest.TestCase):
    def test_engine_view_reads_only_numbering_2_stage_0_to_6(self):
        for s in (0, 1, 2, 5, 6):
            self.assertEqual(kv_ledger.engine_view({"stage": s, "stage_numbering": 2}), (s, False))
        self.assertEqual(kv_ledger.engine_view({"stage": 5, "stage_numbering": 2}), (5, False))
        self.assertEqual(kv_ledger.engine_view({"stage": 3, "stage_numbering": 2}), (3, True))
        self.assertEqual(kv_ledger.engine_view({"stage": 4, "stage_numbering": 2, "sub_state": "rework"}), (4, False))
        for bad in ({"stage": 2}, {"stage": 2, "stage_numbering": 1}, {"stage": 7, "stage_numbering": 2}, {"stage": 8, "stage_numbering": 2}, {"stage": 3, "stage_numbering": 3}, {"stage": 3, "stage_numbering": True}, {"stage": True, "stage_numbering": 2}, None, "x"):
            with self.subTest(bad=bad):
                self.assertRaises(NC, kv_ledger.engine_view, bad)

    def test_plan_for_row_and_row_engine_stage_refuse_the_old_numbers(self):
        for r in ({"stage": 1}, {"stage": 1, "stage_numbering": 1}):
            with self.subTest(r=r):
                self.assertRaises(NC, kv_ledger.plan_for_row, r, 2)
                self.assertRaises(NC, kv_ledger.plan_move, r, "1", 2)
        for r in ({"stage": 1}, {"stage": 1, "stage_numbering": 1}, {"stage": 7, "stage_numbering": 2}):
            with self.subTest(r=r):
                self.assertRaises(NC, kv_ledger.row_engine_stage, r, "1")
        self.assertEqual(kv_ledger.plan_for_row({"stage": 3, "stage_numbering": 2}, "4"), (4, "ready_to_merge"))

    def test_intake_writes_stage_numbering_2_and_the_row_reads(self):
        r = kv_intake.new_row({"ticket": "7", "time": "2026-12-01T04:00:00Z", "event_id": "e"}, "t")
        self.assertEqual((r["stage"], r["stage_numbering"]), (0, 2))
        self.assertEqual(sorted(r), ["by", "entered", "hold", "owner", "pr", "release", "row", "src", "stage", "stage_numbering", "title", "ts"])
        self.assertEqual(kv_ledger.engine_view(r), (0, False))

    def test_pure_callers_say_not_checked_never_a_traceback_for_an_outside_row(self):
        old, seven = {"stage": 1}, {"stage": 7, "stage_numbering": 2}
        self.assertIsNone(live_gates.open_stage(seven))
        self.assertIsNone(live_gates.open_stage(old))
        for r in (old, seven):
            s, prov, why = kv_pickup_plan.row_stage(r)
            self.assertEqual((s, prov), (None, False))
            self.assertTrue(why.startswith("not checked"), why)
        self.assertEqual(back_move.plan_kv("1", seven, "2")["code"], 2)
        self.assertEqual(pickup_queue.ready_tickets({"1": old, "2": seven, "3": {"stage": 1, "stage_numbering": 2}})[0], ["3"])
        self.assertEqual([x[0] for x in live_kv_check.outside_rules({"1": old, "2": seven, "3": {"stage": 1, "stage_numbering": 2}})], ["1", "2"])
        self.assertEqual([(s, e, p) for s, e, p, _n, _c in live_kv_check.stage_table_n({"1": old, "2": seven})], [(1, None, False), (7, None, False)])

    def test_stage_renumber_keeps_its_own_old_row_reader(self):
        for r in ({"stage": 1}, {"stage": 7}, {"stage": 8}, {"stage": 3, "sub_state": "qa"}, {"stage": 6, "sub_state": "ready_to_merge"}):
            with self.subTest(r=r):
                self.assertRaises(NC, kv_ledger.engine_view, r)
                self.assertIsNotNone(stage_renumber._old_engine_view(r)[0])
        self.assertEqual([stage_renumber._old_engine_view({"stage": s}) for s in (0, 1, 2, 7, 8)], [(0, False), (1, False), (2, False), (5, False), (6, False)])
        self.assertEqual(stage_renumber._old_engine_view({"stage": 6}), (4, True))
        self.assertEqual(stage_renumber._old_engine_view({"stage": 9}), (None, False))
        kind, p = stage_renumber.plan_row("1", {"stage": 7})
        self.assertEqual((kind, p["new"], p["new_row"]["stage_numbering"]), ("plan", 5, 2))
        kind, p = stage_renumber.plan_row("1", {"stage": 4, "sub_state": "qa"})
        self.assertEqual((kind, p["new"], p["new_sub"]), ("plan", 3, "qa"))
        self.assertEqual(stage_renumber.plan_row("1", {"stage": 4})[0], "refused")
        self.assertEqual(stage_renumber.plan_row("1", {"stage": 4}, True)[1]["new"], 3)
        self.assertEqual(stage_renumber.plan_row("1", {"stage": 5, "stage_numbering": 2})[0], "skip")


if __name__ == "__main__":
    unittest.main()
