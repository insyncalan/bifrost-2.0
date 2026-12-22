"""Row 1878 piece b: the writers dual-write. A row marked stage_numbering 2 is written with the NEW numbers (3 qa, 4 ready_to_merge or rework, 5 Merged, 6 Released) and keeps the marker;
a row with no marker or 1 is written with the old numbers as before. Every stage write goes through kv_ledger.plan_for_row (via plan_move). Pure rows and a fake guard, nothing live."""
import asyncio
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import back_move, cutover, kv_ledger, seed_stage  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402

NC = kv_ledger.NotChecked
ROOT = os.path.join(HERE, "..", "..")


def row(stage, sub=None, numbering="absent", **kw):
    r = dict(stage=stage, title="t", **kw)
    if sub is not None:
        r["sub_state"] = sub
    if numbering != "absent":
        r["stage_numbering"] = numbering
    return r


class Entry:
    def __init__(self, v, rev):
        self.value, self.revision = json.dumps(v).encode(), rev


class FakeBucket:
    def __init__(self, rows):
        self.rows = dict(rows)

    async def get(self, k):
        return Entry(self.rows[k], 7)


class FakeGuard:
    def __init__(self):
        self.writes = []

    async def write(self, b, key, new, **kw):
        self.writes.append((key, new, kw))
        return 8


class NewNumbers(unittest.TestCase):
    def test_a_numbering_2_row_is_written_with_the_new_numbers_and_keeps_the_marker(self):
        want = {"3": (3, "qa"), "4": (4, "ready_to_merge"), 3: (3, "qa"), 4: (4, "ready_to_merge")}      # CHANGED (stage 7 gate): 5, 6, merged, released, 7, 8 are refused, see StageSevenGate
        for step, (st, sub) in want.items():
            m = kv_ledger.plan_move(row(2, numbering=2), "1", step)
            self.assertEqual((m["to"], m["sub"], m["changed"]), (st, sub, True), step)
            self.assertEqual(m["new"]["stage"], st)
            self.assertEqual(m["new"]["stage_numbering"], 2)
            self.assertEqual(m["new"].get("sub_state"), sub)
            self.assertEqual(kv_ledger.engine_view(m["new"])[0], int(step))
        # never the old numbers 6 for ready to merge, 7 or 8 for merged / released
        self.assertNotEqual(kv_ledger.plan_move(row(2, numbering=2), "1", "4")["new"]["stage"], 6)
        # rework: 4 + rework, from engine stage 3 or 4 only
        for r in (row(3, "qa", numbering=2), row(4, "ready_to_merge", numbering=2)):
            m = kv_ledger.plan_move(r, "1", "4R")
            self.assertEqual((m["new"]["stage"], m["new"]["sub_state"], m["new"]["stage_numbering"]), (4, "rework", 2))
        for r in (row(2, numbering=2), row(5, numbering=2), row(6, numbering=2)):
            with self.assertRaises(NC):
                kv_ledger.plan_move(r, "1", "4R")
        # a move to 0..2 and every other field kept
        m = kv_ledger.plan_move(row(5, numbering=2, pr=9), "1", "1")
        self.assertEqual((m["new"]["stage"], m["new"]["pr"], m["new"]["stage_numbering"], "sub_state" in m["new"]), (1, 9, 2, False))
        # already there: no write, no change (sub_state counts)
        for r, step in ((row(5, numbering=2), "5"), (row(4, "rework", numbering=2), "4R"), (row(3, "qa", numbering=2), "3")):
            self.assertFalse(kv_ledger.plan_move(r, "1", step)["changed"])
        self.assertTrue(kv_ledger.plan_move(row(4, "rework", numbering=2), "1", "4")["changed"])      # rework -> ready_to_merge is a sub_state change under the same stage

    def test_a_row_with_no_marker_or_marker_1_is_still_written_with_the_old_numbers(self):
        for num in ("absent", 1):
            for step in ("3", "4", "5", "6", "merged", "released", "7", "8"):      # row 1878 step 6b: refused now, nothing planned (was written with the old numbers)
                with self.assertRaises(NC, msg=(num, step)):
                    kv_ledger.plan_move(row(2, numbering=num), "1", step)
        with self.assertRaises(NC):
            kv_ledger.plan_move(row(5, "qa"), "1", "4R")
        with self.assertRaises(NC):
            kv_ledger.plan_for_row(row(4), 5)
        self.assertEqual(kv_ledger.KVLedger.plan(5, 4), (7, None))      # the old table is kept, plan_for_row no longer reads it

    def test_an_unknown_numbering_or_step_or_row_is_refused_and_nothing_is_planned(self):
        for bad in (3, 0, True, "2", None):
            with self.assertRaises(NC):
                kv_ledger.plan_move(row(2, numbering=bad), "1", "5")
            with self.assertRaises(NC):
                kv_ledger.plan_for_row(row(2, numbering=bad), "5")
        for step in ("9", "x", 7.5, None):
            with self.assertRaises(NC):
                kv_ledger.plan_for_row(row(2, numbering=2), step)
        with self.assertRaises(NC):
            kv_ledger.plan_move(None, "1", "5")

    def test_the_move_writes_through_the_guard_once_with_the_new_row_and_the_marker(self):
        g = FakeGuard()
        kvl = kv_ledger.KVLedger(FakeBucket({"1": row(4, "ready_to_merge", numbering=2, pr=3)}), g, by="t", loop=asyncio.new_event_loop(), stage_sender=FakeStageSender()); kvl.stage_sender.bind(kvl)
        res = kvl.move("1", "3", "cmd", "why", apply=True)      # CHANGED (stage 7 gate): was a move to 5; 5 is refused now
        self.assertEqual((res["frm"], res["to"], res["applied"], res["rev"]), (4, 3, True, None))
        (key, new, kw), = g.writes
        self.assertEqual((key, new["stage"], new["sub_state"], new["stage_numbering"], new["pr"], kw["mode"], kw["last"]), ("1", 3, "qa", 2, 3, "update", 7))
        g2 = FakeGuard()
        kvl2 = kv_ledger.KVLedger(FakeBucket({"1": row(2)}), g2, by="t", loop=asyncio.new_event_loop(), stage_sender=FakeStageSender()); kvl2.stage_sender.bind(kvl2)
        with self.assertRaises(NC):      # row 1878 step 6b: a row without the marker is refused, nothing written (was a write of stage 7)
            kvl2.move("1", "5", "cmd", "why", apply=True)
        self.assertEqual(g2.writes, [])
        kvl.move("1", "3", "cmd", "why", apply=False)
        self.assertEqual(len(g.writes), 1)      # a dry run writes nothing


GATED = ("5", "6", "merged", "released", "7", "8", "MERGED", "Released", 5, 6, 7, 8)
WORDS = "waits for the stage 7 gate piece, nothing written"


class StageSevenGate(unittest.TestCase):
    def test_a_numbering_2_move_to_5_or_6_is_refused_and_writes_nothing_by_every_path(self):
        for step in GATED:
            to = 5 if str(step).lower() in ("5", "7", "merged") else 6      # row 1965: 5 and 7 and merged are engine 5 (Merged), 6 and 8 and released are engine 6 (Released)
            for r in (row(2, numbering=2), row(4, "ready_to_merge", numbering=2), row(3, "qa", numbering=2)):
                m = kv_ledger.plan_move(r, "1", step)      # was assertRaises(NC): now planned, written with the new number and the marker
                self.assertEqual((m["to"], m["sub"], m["changed"], m["new"]["stage"], m["new"]["stage_numbering"]), (to, None, True, to, 2), step)
                self.assertEqual(kv_ledger.plan_for_row(r, step), (to, None))
            p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), step, done_check="c")
            if to == 5:
                self.assertEqual((p["code"], p["move"]["to"]), (0, 5), step)
            else:
                self.assertEqual((p["code"], p["move"]), (2, None), step)      # row 2191: 4 -> 6 skips Merged, one stage at a time
            g = FakeGuard()
            kvl = kv_ledger.KVLedger(FakeBucket({"1": row(4, "ready_to_merge", numbering=2)}), g, by="t", loop=asyncio.new_event_loop(), stage_sender=FakeStageSender()); kvl.stage_sender.bind(kvl)
            self.assertFalse(kvl.move("1", step, "cmd", "why", apply=False)["applied"])      # a dry run writes nothing
            self.assertEqual(g.writes, [], step)
            self.assertTrue(kvl.move("1", step, "cmd", "why", apply=True)["applied"])      # the live move writes once, stage to, marker kept
            (_, new, _), = g.writes
            self.assertEqual((new["stage"], new["stage_numbering"], new.get("sub_state")), (to, 2, None), step)
        # row 1878 step 6b: numbering 1 / absent rows are refused (were written with 7 and 8)
        with self.assertRaises(NC):
            kv_ledger.plan_move(row(2), "1", "5")
        # a row already at 5 or 6 is no write (unchanged)
        self.assertFalse(kv_ledger.plan_move(row(5, numbering=2), "1", "merged")["changed"])
        self.assertFalse(kv_ledger.plan_move(row(6, numbering=2), "1", "8")["changed"])

    def test_the_refusal_text_names_the_stage_7_gate_piece_and_the_step_as_given(self):
        # row 1965: the temporary refusal is gone, so its text is gone: a move to 5 or 6 is planned (no NC), and the step "as given" is still named by the other refusals (an unknown step)
        for step in ("5", "MERGED", 6, "8"):
            self.assertIn(kv_ledger.plan_for_row(row(4, "ready_to_merge", numbering=2), step)[0], (5, 6))
        for step in ("9", "x"):
            with self.assertRaises(NC) as c:
                kv_ledger.plan_for_row(row(4, "ready_to_merge", numbering=2), step)
            self.assertNotIn(WORDS, str(c.exception))
            self.assertNotIn("stage 7 gate piece", str(c.exception))
            self.assertEqual(str(c.exception), "engine stage %r is not in the stage map" % (step,))

    def test_steps_0_to_4r_are_still_written_with_the_new_numbers_by_every_path(self):
        want = {"0": (0, None), "1": (1, None), "2": (2, None), "3": (3, "qa"), "4": (4, "ready_to_merge"), "4R": (4, "rework"), "4r": (4, "rework")}
        for step, (st, sub) in want.items():
            r = row(3, "qa", numbering=2) if step in ("4", "4R", "4r") else row(4, "rework", numbering=2)
            m = kv_ledger.plan_move(r, "1", step)
            self.assertEqual((m["to"], m["sub"], m["changed"], m["new"]["stage_numbering"]), (st, sub, True, 2), step)
            if step in ("3", "4", "4R", "4r"):
                p = back_move.plan_kv("1", r, step, done_check="c")
                self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, st, sub), step)
                g = FakeGuard()
                kvl = kv_ledger.KVLedger(FakeBucket({"1": r}), g, by="t", loop=asyncio.new_event_loop(), stage_sender=FakeStageSender()); kvl.stage_sender.bind(kvl)
                self.assertTrue(kvl.move("1", step, "cmd", "why", apply=True)["applied"])
                (_, new, _), = g.writes
                self.assertEqual((new["stage"], new.get("sub_state"), new["stage_numbering"]), (st, sub, 2), step)


class Sites(unittest.TestCase):
    def test_back_move_plans_a_numbering_2_row_with_the_new_numbers(self):
        p = back_move.plan_kv("1", row(3, "qa", numbering=2), "4", done_check="c")      # forward by engine stage, with the done-check
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, 4, "ready_to_merge"))
        p = back_move.plan_kv("1", row(3, "qa", numbering=2), "4")
        self.assertEqual(p["code"], 2)
        self.assertIn("--done-check", p["lines"][0])
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "4R")
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, 4, "rework"))
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "5", done_check="c")      # row 1965: planned to 5 again (the evidence gate is the guard's merge_gate)
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, 5, None))
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "4")      # the same engine stage: no forward move, no done-check asked
        self.assertEqual((p["code"], p["move"]), (0, None))
        p = back_move.plan_kv("1", row(5, numbering=2), "5", done_check="c")
        self.assertEqual((p["code"], p["move"]), (0, None))
        p = back_move.plan_kv("1", row(4, "ready_to_merge"), "5", done_check="c")      # no marker: the old number
        self.assertEqual((p["code"], p["move"]), (2, None))      # row 1878 step 6b: refused (was planned to the old 7)
        self.assertIn("is not 2", p["lines"][0])

    def test_seed_stage_and_cutover_write_a_numbering_2_row_by_the_one_function(self):
        rows = {"1": row(0, numbering=2), "2": row(0)}
        items = {"1": {"status": "5 Merged"}, "2": {"status": "5 Merged"}}      # a board status that maps straight to engine stage 5
        code, out, todo = seed_stage.decide_kv(rows, items, {}, {})
        self.assertEqual([(m["ticket"], m["to"]) for m in out["moves"]], [("1", 5)])      # row 1965: the numbering 2 row is planned to 5 again; row 1878 step 6b: the unmarked one is refused
        self.assertEqual([t for t, _ in out["not_checked"]], ["2"])
        m = kv_ledger.plan_move(row(3, "qa", numbering=2), "1", 0)      # the cutover call: stage 0 keeps the marker and drops the sub_state
        self.assertEqual((m["new"]["stage"], m["new"]["stage_numbering"], "sub_state" in m["new"]), (0, 2, False))
        bad, entries = cutover.plan_kv([{"ticket": "1", "title": "t"}], {"1": row(3, "qa", numbering=2)})
        self.assertEqual([(e["kind"], e["frm"], e["to"]) for e in entries] if not bad else bad, [("move", 3, 0)])

    def test_every_writer_goes_through_plan_move_and_none_reads_the_old_tables_itself(self):
        hits = {}
        for base in ("engine/bifrost", "tools", "engine/live_kv"):
            d = os.path.join(ROOT, base)
            for f in sorted(os.listdir(d)):
                if f.endswith(".py"):
                    t = open(os.path.join(d, f)).read()
                    for name in ("ENGINE_TO_KV", "MERGE_NAMES", "KVLedger.plan(", "to_kv("):
                        if name in t:
                            hits.setdefault(name, []).append(base + "/" + f)
        self.assertEqual(hits.get("ENGINE_TO_KV"), ["engine/bifrost/kv_ledger.py"])
        self.assertEqual(hits.get("MERGE_NAMES"), ["engine/bifrost/kv_ledger.py"])
        self.assertEqual([x for x in hits.get("KVLedger.plan(", []) if x != "engine/bifrost/kv_ledger.py"], [])      # row 1878 step 6b: plan_for_row no longer calls the old plan, so the call text may be absent; where it appears it is still only in kv_ledger.py
        self.assertNotIn("KVLedger.plan(", open(os.path.join(ROOT, "engine/bifrost/kv_ledger.py")).read().split("def plan_for_row", 1)[1].split("\ndef ", 1)[0])      # and plan_for_row itself does not call it
        # a stage is written by KVLedger.move only; the other guard.write callers set one named field (gh_state, parts (row_parts), read_record, live_gates, ready_fix_live: ready_hash and the create-once history keys; tools/sweep_tick.py: the one `sweep` marker field, only for a write its ALLOWED set names; tools/builder_assign_tick.py: the one `builder` field, compare-and-set on the revision read, refused when a builder is set), never `stage`; merge_event and qa_record take their stage from kv_ledger.plan_move (no table of their own, qa_record: pinned in test_g11_qa_apply_live Apply.test_qa_record_numbers_its_moves_through_plan_move); a new caller must be read before it joins this list
        w = []
        for base in ("engine/bifrost", "tools"):
            for f in sorted(os.listdir(os.path.join(ROOT, base))):
                if f.endswith(".py") and re.search(r"guard\.write\(", open(os.path.join(ROOT, base, f)).read()):
                    w.append(base + "/" + f)
        self.assertEqual(w, ["engine/bifrost/controls.py", "engine/bifrost/gate_results.py", "engine/bifrost/gh_state_writer.py", "engine/bifrost/kv_ledger.py", "engine/bifrost/live_gates.py", "engine/bifrost/merge_event.py", "engine/bifrost/pr_set.py", "engine/bifrost/qa_record.py", "engine/bifrost/read_record.py", "engine/bifrost/ready_fix_live.py", "tools/builder_assign_tick.py", "tools/entered_backfill_cli.py", "tools/merge_queued_tick.py", "tools/plan_tick.py", "tools/row_parts.py", "tools/sweep_tick.py"])


if __name__ == "__main__":
    unittest.main()
