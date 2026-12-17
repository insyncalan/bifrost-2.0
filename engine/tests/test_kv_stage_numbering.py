"""Row 1878 step 1 (AP1, AP2): the KV readers decide by the row's `stage_numbering` (absent or 1 = the OLD numbers, 2 = the NEW numbers), never by the stage number alone.
The writers (ENGINE_TO_KV, MERGE_NAMES, plan) still write the OLD numbers in this step. Pure rows, no store, nothing written."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, "..", "live_kv"))
from bifrost import back_move, entry_facts, kv_ledger, kv_pickup_plan, seed_stage  # noqa: E402
import drift_daily  # noqa: E402
import drift_hourly  # noqa: E402
import ledger_recompute_daily  # noqa: E402
import qa_tick  # noqa: E402
import release_tick  # noqa: E402
import rework_tick  # noqa: E402
import shadow_daily  # noqa: E402
import live_kv_check  # noqa: E402

NC = kv_ledger.NotChecked


def row(stage, sub=None, numbering="absent", **kw):
    r = dict(stage=stage, **kw)
    if sub is not None:
        r["sub_state"] = sub
    if numbering != "absent":
        r["stage_numbering"] = numbering
    return r


BAD_NUMBERINGS = (3, 0, True, False, "2", "1", None, 2.0, [2])


class DualRead(unittest.TestCase):
    def test_old_5_reads_passed_and_new_5_merged_are_told_apart_by_stage_numbering(self):
        ev = kv_ledger.engine_view
        # row 1878 step 6b: the OLD numbers (absent or 1) are REFUSED by engine_view (were read: 5 Reads passed = engine 3, 7 = 5, 8 = 6)
        for num in ("absent", 1):
            for r in (row(5, numbering=num), row(5, "qa", numbering=num), row(5, "rework", numbering=num), row(6, numbering=num), row(7, numbering=num), row(8, numbering=num),
                      row(4, "ready_to_merge", numbering=num), row(0, numbering=num), row(1, numbering=num), row(2, numbering=num)):
                self.assertRaises(NC, ev, r)
        # the NEW numbers: the stage is the engine stage
        self.assertEqual(ev(row(5, numbering=2)), (5, False))
        self.assertEqual(ev(row(6, numbering=2)), (6, False))
        self.assertEqual([ev(row(s, numbering=2))[0] for s in (0, 1, 2)], [0, 1, 2])
        self.assertEqual(ev(row(3, "qa", numbering=2)), (3, False))
        self.assertEqual(ev(row(3, numbering=2)), (3, True))
        self.assertEqual(ev(row(4, "ready_to_merge", numbering=2)), (4, False))
        self.assertEqual(ev(row(4, "rework", numbering=2)), (4, False))
        self.assertEqual(ev(row(4, numbering=2)), (4, True))
        # the same number 5 and 6: only the field 2 is read, the unmarked row is refused
        for st in (5, 6):
            self.assertRaises(NC, ev, row(st))
            self.assertEqual(ev(row(st, numbering=2)), (st, False))
        # pairs outside the rules: (None, False); 7 and 8 under numbering 2 and an unknown numbering: refused (NotChecked)
        for r in (row(5, "qa", numbering=2), row(6, "rework", numbering=2), row(3, "rework", numbering=2), row(4, "qa", numbering=2), row(1, "qa", numbering=2)):
            self.assertEqual(ev(r), (None, False), r)
        for r in (row(7, numbering=2), row(8, numbering=2)):
            self.assertRaises(NC, ev, r)
        for bad in BAD_NUMBERINGS:
            for st in (1, 5, 7):
                self.assertRaises(NC, ev, row(st, numbering=bad))
                with self.assertRaises(NC):
                    kv_ledger.row_engine_stage(row(st, numbering=bad), "9")
        with self.assertRaises(NC):
            kv_ledger.row_engine_stage(row(7, numbering=2), "9")
        self.assertEqual(kv_ledger.row_engine_stage(row(5, numbering=2), "9"), (5, False))
        with self.assertRaises(NC):
            kv_ledger.row_engine_stage(row(5, "qa"), "9")
        stages, outside = kv_ledger.engine_stages_split({"1": row(5), "2": row(5, numbering=2), "3": row(7, numbering=2), "4": row(7, numbering=9), "5": row(8)})
        self.assertEqual(stages, {"2": 5})
        self.assertEqual(sorted(outside), ["1", "3", "4", "5"])
        self.assertEqual([kv_ledger.kv_stage_of(r) for r in (row(8), row(8, numbering=2), row(6, numbering=2), row(1, numbering=3))], [8, None, 6, None])

    def test_the_writers_still_write_the_old_numbers(self):
        self.assertEqual(kv_ledger.KVLedger.plan(5), (7, None))
        self.assertEqual(kv_ledger.KVLedger.plan(6), (8, None))
        self.assertEqual(kv_ledger.KVLedger.plan("4"), (6, "ready_to_merge"))
        self.assertEqual(kv_ledger.STAGE_NAMES_KV[5], "Merged")      # row 1878 step 6b: the KV table is the new 0..6 (7 and 8 are gone)
        self.assertNotIn(7, kv_ledger.STAGE_NAMES_KV)
        with self.assertRaises(NC):      # plan_for_row no longer reads the old table: an unmarked row is refused
            kv_ledger.plan_move(row(4, "ready_to_merge"), "1", "5")
        # a move of a numbering 2 row to a stage that needs a number written: never written with the old numbers (row 1965: it was refused, it is now planned with the NEW number 5 and the marker)
        m5 = kv_ledger.plan_move(row(4, "ready_to_merge", numbering=2), "1", "5")
        self.assertEqual((m5["changed"], m5["new"]["stage"], m5["new"]["stage_numbering"], "sub_state" in m5["new"]), (True, 5, 2, False))
        self.assertNotEqual(m5["new"]["stage"], 7)
        self.assertFalse(kv_ledger.plan_move(row(5, numbering=2), "1", "5")["changed"])
        self.assertFalse(kv_ledger.plan_move(row(4, "ready_to_merge", numbering=2), "1", "4")["changed"])
        m = kv_ledger.plan_move(row(4, "ready_to_merge", numbering=2), "1", "2")      # 0..2 are the same number in both: a plain move that keeps the marker
        self.assertEqual((m["changed"], m["new"]["stage"], m["new"]["stage_numbering"], "sub_state" in m["new"]), (True, 2, 2, False))
        with self.assertRaises(NC):
            kv_ledger.plan_move(row(1, numbering=3), "1", "2")

    def test_every_kv_tool_reads_a_numbering_2_row_and_refuses_an_unknown_numbering(self):
        new5, old5, bad = row(5, numbering=2), row(5), row(5, numbering=3)
        # kv_ledger accessors
        k = kv_ledger.KVLedger.__new__(kv_ledger.KVLedger)
        k.get = lambda t: ({"1": new5, "2": old5, "3": row(7, numbering=2), "4": bad}[t], 1)
        self.assertEqual([k.kv_stage(t) for t in "1234"], [5, 5, None, None])
        self.assertEqual([k.engine_stage(t)[0] for t in "1"], [5])
        for t in "234":      # row 1878 step 6b: the unmarked row (2) is refused too
            with self.assertRaises(NC):
                k.engine_stage(t)
        # kv_pickup_plan
        self.assertEqual(kv_pickup_plan.row_stage(new5)[:2], (5, False))
        self.assertEqual(kv_pickup_plan.row_stage(old5)[:2], (None, False))      # row 1878 step 6b: refused (was (3, True))
        self.assertIsNone(kv_pickup_plan.row_stage(bad)[0])
        self.assertIsNone(kv_pickup_plan.row_stage(row(7, numbering=2))[0])
        # entry_facts: the state name by numbering, merged / busy by engine stage
        rows = {"1": new5, "2": old5, "3": row(2, numbering=2), "4": bad, "5": row(3, "qa", numbering=2)}
        self.assertEqual(entry_facts.kv_ledger_facts(rows, "1")[0]["state"], "Merged")
        with self.assertRaises(NC):      # row 1878 step 6b: the unmarked row is refused (was state "Reads passed")
            entry_facts.kv_ledger_facts(rows, "2")
        self.assertEqual(entry_facts.kv_ledger_facts(rows, "5")[0]["state"], "QA (qa)")
        with self.assertRaises(NC):
            entry_facts.kv_ledger_facts(rows, "4")
        self.assertIs(entry_facts.kv_merged(rows, "1"), True)
        with self.assertRaises(NC):
            entry_facts.kv_merged(rows, "2")
        with self.assertRaises(NC):
            entry_facts.kv_merged(rows, "4")
        self.assertEqual(entry_facts.kv_busy(rows, "x"), [("3", 2), ("5", 3)])
        # seed_stage: a numbering 2 row at 0 is Backlog; another number or an unknown numbering is refused
        r0 = {"1": row(0, numbering=2), "2": row(0, numbering=3), "3": row(5, numbering=2), "4": row(7, numbering=2)}
        refused = dict(seed_stage.plan_kv(r0, {}, {}, {})[2])
        self.assertNotIn("1", refused)
        self.assertEqual(sorted(refused), ["2", "3", "4"])
        # back_move: a numbering 2 row is compared by engine stage; an unknown numbering is NOT CHECKED
        p = back_move.plan_kv("1", row(3, "qa", numbering=2), "4")
        self.assertEqual(p["code"], 2)
        self.assertIn("--done-check", p["lines"][0])
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "3")      # backward by engine stage; CHANGED (row 1878 piece b): this was code 2 (no new-number write); it is now planned with the new numbers
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, 3, "qa"))
        self.assertEqual(p["code"], 0)
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "1")
        self.assertEqual((p["code"], p["move"]["to"]), (0, 1))
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "4")      # the same engine stage is no forward move (new 4 is not below old 6)
        self.assertEqual((p["code"], p["move"]), (0, None))
        p = back_move.plan_kv("1", bad, "1")
        self.assertEqual(p["code"], 2)
        self.assertIn("stage_numbering", p["lines"][0])
        # drift_daily / drift_hourly (by name), shadow_daily, qa_tick, release_tick, rework_tick, ledger_recompute_daily, live_kv_check
        for mod in (drift_daily, drift_hourly):
            self.assertEqual(mod.kv_row_status(new5, "1")[1], 5)
            for r in (old5, bad, row(7, numbering=2)):
                with self.assertRaises(NC):
                    mod.kv_row_status(r, "3")
        side = shadow_daily.kv_engine_side({"1": new5, "2": old5, "3": bad}, None)
        self.assertEqual(sorted(side["tickets"]), ["1"])
        self.assertEqual(side["skip"], {"2", "3"})
        self.assertEqual(len(side["not_checked"]), 2)
        t, nc = qa_tick._tickets({"1": row(3, "qa", numbering=2, qa_assignee="hawkeye"), "2": old5, "3": bad, "4": row(7, numbering=2), "5": row(4, "ready_to_merge", numbering=2)})
        self.assertEqual((sorted(t), len(nc)), (["1"], 3))
        t, nc = release_tick.kv_tickets({"1": dict(new5, gh_state={"merge_sha": "a" * 40}), "2": dict(old5, gh_state={"merge_sha": "b" * 40}), "3": bad})
        self.assertEqual({k: v["stage"] for k, v in t.items()}, {"1": 5})
        self.assertEqual(len(nc), 2)
        t, nc = rework_tick.kv_tickets({"1": row(4, "rework", numbering=2), "2": row(5, "rework"), "3": row(4, "rework", numbering=3), "4": row(7, numbering=2)}, {})
        self.assertEqual((sorted(t), len(nc)), (["1"], 3))
        c = ledger_recompute_daily.kv_check({"1": new5, "2": row(3, numbering=2), "3": bad, "4": row(8, numbering=2)})
        self.assertEqual((c["provisional"], len(c["outside"])), (["2"], 2))
        lines = "\n".join(live_kv_check.summary_lines({"1": new5, "2": old5, "3": bad, "4": row(7, numbering=2)}))
        self.assertIn("KV 5 (Merged, stage_numbering 2) -> engine 5", lines)
        self.assertIn("KV 5 (old numbering, refused) -> NOT CHECKED (outside the rules): 1", lines)      # row 1878 step 6b: was "KV 5 (Reads passed) -> engine 3 provisional"
        self.assertIn("rows outside the stage rules (NOT CHECKED): 3", lines)
        self.assertEqual([x[0] for x in live_kv_check.outside_rules({"1": new5, "3": bad, "4": row(7, numbering=2)})], ["3", "4"])
        self.assertEqual([x[0] for x in live_kv_check.outside_rules({"1": new5, "2": old5, "3": bad, "4": row(7, numbering=2)})], ["2", "3", "4"])


class Final(unittest.TestCase):
    """Row 1878 step 6 (AP8): the old numbers are refused by the engine reader and by the guard. Pure rows and an in-memory bucket, nothing live."""

    def test_7_and_8_and_a_row_without_numbering_2_are_refused_by_guard_and_engine_view(self):
        import asyncio
        import json
        sys.path.insert(0, HERE)
        import guard_numbering2
        guard_numbering2.use()   # tower-ref + the two guard patches
        import ledger_guard as lg

        class Bucket:
            def __init__(self):
                self.d = {}

            async def put(self, k, data):
                self.d[k] = json.loads(data)
                return 1

        for r in (row(7), row(8), row(7, numbering=1), row(3), row(3, numbering=1), row(5, numbering=2) | {"stage": 7}):
            with self.subTest(engine_view=r):
                self.assertRaises(NC, kv_ledger.engine_view, r)
        for r in (row(3), row(3, numbering=1)):
            with self.subTest(kv_stage_name=r):
                self.assertRaises(NC, kv_ledger.kv_stage_name, r)
        self.assertEqual(sorted(kv_ledger.STAGE_NAMES_KV), [0, 1, 2, 3, 4, 5, 6])
        self.assertEqual(kv_ledger.STAGE_NAMES_KV[5], "Merged")
        for r in (row(7, numbering=2), row(8, numbering=2), row(7), row(3), row(3, numbering=1)):
            b = Bucket()
            with self.subTest(guard=r):
                with self.assertRaises(lg.DirectWriteRefused):
                    asyncio.run(lg.write(b, "1", r, by="t", cmd="t", mode="put"))
                self.assertEqual(b.d, {})
        b = Bucket()
        asyncio.run(lg.write(b, "1", row(5, numbering=2), by="t", cmd="t", mode="put"))
        self.assertEqual(b.d["1"]["stage"], 5)
        asyncio.run(lg.write(b, "doc", {"body": "x"}, by="t", cmd="t", mode="put"))      # a row with no stage (issue body, history) is not an ITEMS row: still written
        self.assertEqual(b.d["doc"], {"body": "x"})


if __name__ == "__main__":
    unittest.main()
