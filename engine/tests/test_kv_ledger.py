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

    def test_engine_3_4_4R_are_not_checked_until_a_ruling(self):      # name kept; ruling R1: 3 and 4 map now, 4R needs a row at KV 3..6; unknown steps stay NOT CHECKED
        with self.assertRaises(kv_ledger.NotChecked):
            kv_ledger.KVLedger.to_kv("4R")
        for s in (9, "x"):
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.KVLedger.to_kv(s)

    def test_engine_3_and_4_map_to_kv_3_and_6_with_a_sub_state(self):
        self.assertEqual(kv_ledger.KVLedger.plan(3), (3, "qa"))
        self.assertEqual(kv_ledger.KVLedger.plan("4"), (6, "ready_to_merge"))
        self.assertEqual(kv_ledger.KVLedger.plan(5), (7, None))

    def test_4R_keeps_the_stage_3_to_6_else_not_checked(self):
        for cur in (3, 4, 5, 6):
            self.assertEqual(kv_ledger.KVLedger.plan("4R", cur), (cur, "rework"))
            self.assertEqual(kv_ledger.KVLedger.plan("4r", cur), (cur, "rework"))
        for cur in (None, 0, 2, 7, 8, True):
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.KVLedger.plan("4R", cur)
        with self.assertRaises(kv_ledger.NotChecked):
            kv_ledger.KVLedger.to_kv("4R")

    def test_engine_view_every_pair(self):
        want_none = {(s, sub) for s in (0, 1, 2, 7, 8) for sub in ("qa", "ready_to_merge", "rework")} | {(s, "qa") for s in (6,)}
        for s in range(9):
            for sub in (None, "qa", "ready_to_merge", "rework"):
                row = {"stage": s} if sub is None else {"stage": s, "sub_state": sub}
                v = kv_ledger.engine_view(row)
                if (s, sub) in want_none:
                    self.assertEqual(v, (None, False), (s, sub))
                elif s in (3, 4, 5, 6):
                    self.assertEqual(v, ((4 if s == 6 else 3), True) if sub is None else ((3 if sub == "qa" else 4), False), (s, sub))
                else:
                    self.assertEqual(v, ({0: 0, 1: 1, 2: 2, 7: 5, 8: 6}[s], False), (s, sub))
        self.assertEqual(kv_ledger.engine_view({"stage": 3, "sub_state": "x"}), (None, False))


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

    def test_sub_state_refines_the_read(self):
        k = kv_ledger.KVLedger(make({"1": {"stage": 4, "sub_state": "qa"}, "2": {"stage": 3, "sub_state": "ready_to_merge"}, "3": {"stage": 5, "sub_state": "rework"},
                                      "4": {"stage": 6}, "5": {"stage": 6, "sub_state": "qa"}, "6": {"stage": 2, "sub_state": "qa"}}), ledger_guard, by="t")
        self.assertEqual([k.engine_stage(t) for t in "1234"], [(3, False), (4, False), (4, False), (4, True)])
        for t in "56":
            with self.assertRaises(kv_ledger.NotChecked):
                k.engine_stage(t)
        self.assertEqual(k.engine_stages(), {"1": 3, "2": 4, "3": 4, "4": 4})

    def test_accessors_return_the_value_or_none(self):
        qa = {"abcd1234": [{"verdict": "PASS"}]}
        k = kv_ledger.KVLedger(make({"1": {"stage": 3, "ready_hash": "h1", "entry_head": "e1", "qa": qa, "builder": "b1", "sub_state": "qa"}, "2": {"stage": 3}}), ledger_guard, by="t")
        self.assertEqual((k.ready_hash("1"), k.entry_head("1"), k.builder("1"), k.sub_state("1")), ("h1", "e1", "b1", "qa"))
        self.assertEqual(k.qa_results("1", "abcd1234"), [{"verdict": "PASS"}])
        self.assertIsNone(k.qa_results("1", "ffffffff"))
        for f in (k.ready_hash, k.entry_head, k.builder, k.sub_state):
            self.assertIsNone(f("2"))
            self.assertIsNone(f("99"))
        self.assertIsNone(k.qa_results("2", "abcd1234"))
        self.assertIsNone(k.qa_results("99", "abcd1234"))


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
            self.k.move("1", "4R", "back_move", "t", apply=True)      # the row is at KV 2: 4R has no stage 3..6 to keep
        with self.assertRaises(kv_ledger.NotChecked):
            self.k.move("1", 9, "back_move", "t", apply=True)
        with self.assertRaises(kv_ledger.NotChecked):
            self.k.move("99", 1, "back_move", "t", apply=True)
        self.assertEqual(self.k.kv_stage("1"), 2)

    def lines(self):
        with open(self.log) as f:
            return f.read().strip().splitlines()

    def test_engine_3_goes_to_kv_3_with_sub_state_qa(self):
        r = self.k.move("1", 3, "m", "t", apply=True)
        self.assertEqual((r["to"], r["sub"], r["applied"]), (3, "qa", True))
        row = self.k.get("1")[0]
        self.assertEqual((row["stage"], row["sub_state"], row["title"]), (3, "qa", "t"))
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("sub_state null -> qa", self.lines()[0])

    def test_engine_4_goes_to_kv_6_with_ready_to_merge_and_5_clears_it(self):
        self.k.move("1", 4, "m", "t", apply=True)
        self.assertEqual(self.k.engine_stage("1"), (4, False))
        self.assertEqual((self.k.kv_stage("1"), self.k.sub_state("1")), (6, "ready_to_merge"))
        self.k.move("1", 5, "m", "t", apply=True)
        self.assertEqual((self.k.kv_stage("1"), "sub_state" in self.k.get("1")[0]), (7, False))
        self.assertEqual(len(self.lines()), 2)

    def test_4R_keeps_the_stage_and_sets_rework_and_going_back_clears_it(self):
        self.k.move("1", 3, "m", "t", apply=True)
        r = self.k.move("1", "4R", "m", "t", apply=True)
        self.assertEqual((r["frm"], r["to"], r["sub"]), (3, 3, "rework"))
        self.assertEqual((self.k.kv_stage("1"), self.k.sub_state("1"), self.k.engine_stage("1")), (3, "rework", (4, False)))
        self.k.move("1", 2, "m", "t", apply=True)
        self.assertEqual((self.k.kv_stage("1"), self.k.sub_state("1")), (2, None))
        self.assertEqual(len(self.lines()), 3)

    def test_same_stage_and_sub_state_is_a_no_op_and_dry_writes_nothing(self):
        self.k.move("1", 3, "m", "t", apply=True)
        r = self.k.move("1", 3, "m", "t", apply=True)
        self.assertEqual((r["applied"], len(self.lines())), (False, 1))
        r = self.k.move("1", 4, "m", "t")
        self.assertEqual((r["to"], r["applied"], self.k.kv_stage("1"), len(self.lines())), (6, False, 3, 1))

    def test_an_explicit_sub_state_must_match_the_step(self):
        self.k.move("1", 3, "m", "t", apply=True, sub_state="qa")
        for step, sub in ((3, "rework"), (5, "qa"), (2, "ready_to_merge")):
            with self.assertRaises(kv_ledger.NotChecked):
                self.k.move("1", step, "m", "t", apply=True, sub_state=sub)
        self.assertEqual((self.k.kv_stage("1"), len(self.lines())), (3, 1))

    def test_a_move_to_3_with_no_name_is_refused_and_writes_nothing(self):
        k = kv_ledger.KVLedger(make({"1": {"row": 1, "stage": 2}}), ledger_guard, by=" ", log_path=self.log)
        with self.assertRaises(ledger_guard.DirectWriteRefused):
            k.move("1", 3, "m", "t", apply=True)
        self.assertEqual((k.kv_stage("1"), os.path.exists(self.log)), (2, False))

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


class OpenLive(unittest.TestCase):
    def test_a_missing_tower_folder_is_not_checked_and_names_the_folder(self):
        d = tempfile.mkdtemp()
        with self.assertRaises(kv_ledger.NotChecked) as c:
            kv_ledger.open_live("back-move", wo_dir=d)
        self.assertIn("NOT CHECKED: live KV not reachable", str(c.exception))
        self.assertIn(d, str(c.exception))

    def test_a_tower_module_that_does_not_import_is_not_checked_without_a_fallback(self):
        d = tempfile.mkdtemp()
        for n in ("ledger.py", "ledger_guard.py"):
            with open(os.path.join(d, n), "w") as f:
                f.write("raise RuntimeError('x')\n")
        with self.assertRaises(kv_ledger.NotChecked) as c:
            kv_ledger.open_live("back-move", wo_dir=d)
        self.assertIn("did not import", str(c.exception))
