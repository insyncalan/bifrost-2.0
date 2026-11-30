"""kv_ledger: the stage map, the read side and the guarded move, on the in-memory FakeKV (no NATS, no tower file)."""
import asyncio
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REF = os.path.join(HERE, "..", "..", "tower-ref")
sys.path.insert(0, REF)
import fake_kv  # noqa: E402
import ledger_guard  # noqa: E402
from bifrost import kv_ledger  # noqa: E402


def make(rows):
    b = fake_kv.FakeKV()
    loop = asyncio.new_event_loop()
    for k, v in rows.items():
        loop.run_until_complete(b.put(k, json.dumps(v).encode()))
    loop.close()
    return b


class Map(unittest.TestCase):
    def test_by_names_engine_5_is_kv_7_and_6_is_kv_8(self):
        self.assertEqual((kv_ledger.KVLedger.to_kv(5), kv_ledger.KVLedger.to_kv(6)), (7, 8))
        self.assertEqual((kv_ledger.KVLedger.to_kv(0), kv_ledger.KVLedger.to_kv(1), kv_ledger.KVLedger.to_kv(2)), (0, 1, 2))

    def test_engine_3_4_4R_are_not_checked_until_a_ruling(self):
        for s in (3, 4, "4R", "4r", 9, "x"):
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.KVLedger.to_kv(s)


class Reads(unittest.TestCase):
    def setUp(self):
        self.k = kv_ledger.KVLedger(make({"1233": {"row": 1233, "stage": 7}, "1234": {"row": 1234, "stage": 4}, "_keeper_prs": {"x": 1}, "bad": {}}), ledger_guard, by="t")

    def test_rows_are_the_item_keys_only(self):
        self.assertEqual(sorted(self.k.rows()), ["1233", "1234"])

    def test_engine_stage_by_name_and_provisional_flag(self):
        self.assertEqual(self.k.engine_stage("1233"), (5, False))
        self.assertEqual(self.k.engine_stage("1234"), (3, True))
        self.assertEqual(self.k.engine_stage("9"), (None, False))

    def test_engine_stages(self):
        self.assertEqual(self.k.engine_stages(), {"1233": 5, "1234": 3})


class Moves(unittest.TestCase):
    def setUp(self):
        self.log = os.path.join(tempfile.mkdtemp(), "fixes.log")
        self.k = kv_ledger.KVLedger(make({"1": {"row": 1, "stage": 2, "title": "t"}}), ledger_guard, by="back-move", log_path=self.log)

    def test_dry_changes_nothing_and_writes_no_log(self):
        r = self.k.move("1", 1, "back_move", "test")
        self.assertEqual((r["frm"], r["to"], r["applied"]), (2, 1, False))
        self.assertEqual(self.k.kv_stage("1"), 2)
        self.assertFalse(os.path.exists(self.log))

    def test_apply_writes_through_the_guard_and_logs_one_line(self):
        r = self.k.move("1", 1, "back_move", "test", apply=True)
        self.assertTrue(r["applied"])
        self.assertEqual(self.k.kv_stage("1"), 1)
        self.assertEqual(self.k.get("1")[0]["title"], "t")
        with open(self.log) as f:
            lines = f.read().strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("by back-move", lines[0])
        self.assertIn("stage 2 -> 1", lines[0])

    def test_unmapped_stage_and_missing_row_are_not_checked_and_write_nothing(self):
        with self.assertRaises(kv_ledger.NotChecked):
            self.k.move("1", "4R", "back_move", "t", apply=True)
        with self.assertRaises(kv_ledger.NotChecked):
            self.k.move("99", 1, "back_move", "t", apply=True)
        self.assertEqual(self.k.kv_stage("1"), 2)

    def test_a_writer_without_a_name_is_refused_by_the_guard(self):
        k = kv_ledger.KVLedger(make({"1": {"row": 1, "stage": 2}}), ledger_guard, by="", log_path=self.log)
        with self.assertRaises(ledger_guard.DirectWriteRefused):
            k.move("1", 1, "back_move", "t", apply=True)

    def test_a_guarded_bucket_refuses_a_direct_write(self):
        g = ledger_guard.GuardedKV(make({"1": {"row": 1, "stage": 2}}))
        with self.assertRaises(ledger_guard.DirectWriteRefused):
            asyncio.new_event_loop().run_until_complete(g.put("1", b"{}"))


if __name__ == "__main__":
    unittest.main()
