"""kv_ledger: the stage map, the read side over row dicts and the move plan: PURE functions only (no store, no NATS). The store paths are in engine/live_kv/check_moves.py."""
import os
import tempfile
import unittest

from bifrost import kv_ledger

K = kv_ledger.KVLedger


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
        want_none = {(s, sub) for s in (0, 1, 2, 5, 6) for sub in ("qa", "ready_to_merge", "rework")} | {(3, "ready_to_merge"), (3, "rework"), (4, "qa")}
        for s in range(7):
            for sub in (None, "qa", "ready_to_merge", "rework"):
                row = {"stage": s, "stage_numbering": 2} if sub is None else {"stage": s, "stage_numbering": 2, "sub_state": sub}
                v = kv_ledger.engine_view(row)
                if (s, sub) in want_none:
                    self.assertEqual(v, (None, False), (s, sub))
                elif s in (3, 4):
                    self.assertEqual(v, (s, True) if sub is None else (s, False), (s, sub))
                else:
                    self.assertEqual(v, (s, False), (s, sub))
        self.assertEqual(kv_ledger.engine_view({"stage": 3, "stage_numbering": 2, "sub_state": "x"}), (None, False))
        for bad in ({"stage": 3}, {"stage": 3, "stage_numbering": 1}, {"stage": 7, "stage_numbering": 2}, {"stage": 8, "stage_numbering": 2}):      # step 6b: the old numbers and 7/8 are refused
            with self.assertRaises(kv_ledger.NotChecked, msg=bad):
                kv_ledger.engine_view(bad)


class Reads(unittest.TestCase):
    ROWS = {"1233": {"row": 1233, "stage": 5, "stage_numbering": 2}, "1234": {"row": 1234, "stage": 3, "stage_numbering": 2}}

    def test_engine_stage_by_name_and_provisional_flag(self):
        self.assertEqual(kv_ledger.row_engine_stage(self.ROWS["1233"]), (5, False))
        self.assertEqual(kv_ledger.row_engine_stage(self.ROWS["1234"]), (3, True))
        self.assertEqual(kv_ledger.row_engine_stage(None), (None, False))      # no row
        with self.assertRaises(kv_ledger.NotChecked) as cm:      # was (None, False): a row that exists with a stage outside 0..8 must not look like no row
            kv_ledger.row_engine_stage({"stage": 99, "stage_numbering": 2}, "7")
        self.assertEqual(str(cm.exception), "ticket 7: KV stage 99 is not in 0..6")
        for bad in ({"stage": "3", "stage_numbering": 2}, {"stage": True, "stage_numbering": 2}, {"stage": -1, "stage_numbering": 2}, {}, {"stage": 3}, {"stage": 7, "stage_numbering": 2}):
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.row_engine_stage(bad)

    def test_engine_stages(self):
        self.assertEqual(kv_ledger.engine_stages_of(self.ROWS), {"1233": 5, "1234": 3})
        self.assertEqual(kv_ledger.engine_stages_of({"1": {"stage": 2, "stage_numbering": 2, "sub_state": "qa"}, "2": {}}), {})

    def test_sub_state_refines_the_read(self):
        rows = {"1": {"stage": 3, "sub_state": "qa"}, "2": {"stage": 4, "sub_state": "ready_to_merge"}, "3": {"stage": 4, "sub_state": "rework"},
                "4": {"stage": 4}, "5": {"stage": 4, "sub_state": "qa"}, "6": {"stage": 2, "sub_state": "qa"}}
        rows = {k: dict(v, stage_numbering=2) for k, v in rows.items()}
        self.assertEqual([kv_ledger.row_engine_stage(rows[t]) for t in "1234"], [(3, False), (4, False), (4, False), (4, True)])
        for t in "56":
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.row_engine_stage(rows[t], t)
        self.assertEqual(kv_ledger.engine_stages_of(rows), {"1": 3, "2": 4, "3": 4, "4": 4})

    def test_accessors_return_the_value_or_none(self):
        qa = {"abcd1234": [{"verdict": "PASS"}]}
        r1 = {"stage": 3, "ready_hash": "h1", "entry_head": "e1", "qa": qa, "builder": "b1", "sub_state": "qa"}
        r2 = {"stage": 3}
        f = kv_ledger.field_of
        self.assertEqual((f(r1, "ready_hash"), f(r1, "entry_head"), f(r1, "builder"), f(r1, "sub_state")), ("h1", "e1", "b1", "qa"))
        self.assertEqual(kv_ledger.qa_results_of(r1, "abcd1234"), [{"verdict": "PASS"}])
        self.assertIsNone(kv_ledger.qa_results_of(r1, "ffffffff"))
        for n in ("ready_hash", "entry_head", "builder", "sub_state"):
            self.assertIsNone(f(r2, n))
            self.assertIsNone(f(None, n))      # a ticket with no row
        self.assertIsNone(kv_ledger.qa_results_of(r2, "abcd1234"))
        self.assertIsNone(kv_ledger.qa_results_of(None, "abcd1234"))


class Moves(unittest.TestCase):
    """plan_move: what a move would write, decided on a row dict. Nothing is written here."""

    def row(self, **kw):
        return dict({"row": 1, "stage": 2, "title": "t", "stage_numbering": 2}, **kw)

    def test_dry_plans_the_move_and_leaves_the_row_untouched(self):
        row = self.row()
        r = kv_ledger.plan_move(row, "1", 1)
        self.assertEqual((r["frm"], r["to"], r["changed"]), (2, 1, True))
        self.assertEqual(row, self.row())      # the input is not mutated

    def test_apply_plans_the_new_row_with_the_other_fields_kept(self):
        r = kv_ledger.plan_move(self.row(), "1", 1)
        self.assertEqual(r["new"], {"row": 1, "stage": 1, "title": "t", "stage_numbering": 2})

    def test_unmapped_stage_and_missing_row_are_not_checked_and_plan_nothing(self):
        with self.assertRaises(kv_ledger.NotChecked):
            kv_ledger.plan_move(self.row(), "1", "4R")      # the row is at KV 2: 4R has no stage 3..6 to keep
        with self.assertRaises(kv_ledger.NotChecked):
            kv_ledger.plan_move(self.row(), "1", 9)
        with self.assertRaises(kv_ledger.NotChecked) as c:
            kv_ledger.plan_move(None, "99", 1)
        self.assertIn("no row", str(c.exception))

    def test_engine_3_goes_to_kv_3_with_sub_state_qa(self):
        r = kv_ledger.plan_move(self.row(), "1", 3)
        self.assertEqual((r["to"], r["sub"], r["changed"]), (3, "qa", True))
        self.assertEqual((r["new"]["stage"], r["new"]["sub_state"], r["new"]["title"]), (3, "qa", "t"))

    def test_engine_4_goes_to_kv_6_with_ready_to_merge_and_5_clears_it(self):
        r = kv_ledger.plan_move(self.row(), "1", 4)
        self.assertEqual(kv_ledger.row_engine_stage(r["new"]), (4, False))
        self.assertEqual((r["new"]["stage"], r["new"]["sub_state"]), (4, "ready_to_merge"))
        r = kv_ledger.plan_move(r["new"], "1", 5)
        self.assertEqual((r["new"]["stage"], "sub_state" in r["new"]), (5, False))

    def test_4R_keeps_the_stage_and_sets_rework_and_going_back_clears_it(self):
        row = kv_ledger.plan_move(self.row(), "1", 3)["new"]
        r = kv_ledger.plan_move(row, "1", "4R")
        self.assertEqual((r["frm"], r["to"], r["sub"]), (3, 4, "rework"))
        row = r["new"]
        self.assertEqual((row["stage"], row["sub_state"], kv_ledger.row_engine_stage(row)), (4, "rework", (4, False)))
        row = kv_ledger.plan_move(row, "1", 2)["new"]
        self.assertEqual((row["stage"], row.get("sub_state")), (2, None))

    def test_same_stage_and_sub_state_is_a_no_op(self):
        row = kv_ledger.plan_move(self.row(), "1", 3)["new"]
        r = kv_ledger.plan_move(row, "1", 3)
        self.assertEqual((r["changed"], r["new"]), (False, None))
        r = kv_ledger.plan_move(row, "1", 4)      # a different step still plans a change from the same row
        self.assertEqual((r["to"], r["changed"], row["stage"]), (4, True, 3))

    def test_an_explicit_sub_state_must_match_the_step(self):
        self.assertTrue(kv_ledger.plan_move(self.row(), "1", 3, sub_state="qa")["changed"])
        for step, sub in ((3, "rework"), (5, "qa"), (2, "ready_to_merge")):
            with self.assertRaises(kv_ledger.NotChecked):
                kv_ledger.plan_move(self.row(), "1", step, sub_state=sub)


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


class FailedVsMissing(unittest.TestCase):
    def test_classify_read_error(self):
        class KeyNotFoundError(Exception):
            pass

        class KeyDeletedError(KeyNotFoundError):
            pass

        class NoKeysError(Exception):
            pass

        class BucketNotFound(Exception):
            pass
        for e in (KeyNotFoundError(), KeyDeletedError(), NoKeysError(), BucketNotFound()):
            self.assertEqual(kv_ledger.classify_read_error(e), "missing", type(e).__name__)
        for e in (TimeoutError(), ConnectionError("x"), ValueError("bad json"), RuntimeError()):
            self.assertEqual(kv_ledger.classify_read_error(e), "failed", type(e).__name__)

    def test_failed_lines(self):
        self.assertEqual(kv_ledger.failed_lines({"12": "TimeoutError", "9": "ValueError"}),
                         ["NOT CHECKED: read of ticket 9 failed: ValueError", "NOT CHECKED: read of ticket 12 failed: TimeoutError"])
        self.assertEqual(kv_ledger.failed_lines(None), [])


class Outside(unittest.TestCase):
    ROWS = {"1": {"stage": 5, "stage_numbering": 2}, "2": {"stage": 99, "stage_numbering": 2}, "10": {"stage": "x", "stage_numbering": 2}, "3": {"stage": 2, "stage_numbering": 2, "sub_state": "qa"}, "4": {"stage": 3, "stage_numbering": 2}, "5": None}

    def test_split_lists_every_row_outside(self):
        stages, outside = kv_ledger.engine_stages_split(self.ROWS)
        self.assertEqual(stages, {"1": 5, "4": 3})
        self.assertEqual(sorted(outside), ["10", "2", "3"])
        self.assertEqual(outside["2"], "ticket 2: KV stage 99 is not in 0..6")
        self.assertIn("is not in 0..6", outside["10"])
        self.assertIn("sub_state 'qa' is not in the stage rules", outside["3"])
        self.assertEqual(kv_ledger.engine_stages_of(self.ROWS), stages)

    def test_outside_lines_sorted_like_failed_lines(self):
        _s, outside = kv_ledger.engine_stages_split(self.ROWS)
        got = kv_ledger.outside_lines(outside)
        self.assertEqual([x.split(":")[1].strip() for x in got], ["ticket 2", "ticket 3", "ticket 10"])
        self.assertTrue(all(x.startswith("NOT CHECKED: ticket ") for x in got))
        self.assertEqual(kv_ledger.outside_lines(None), [])


if __name__ == "__main__":
    unittest.main()
