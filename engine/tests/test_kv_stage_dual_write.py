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
        want = {"3": (3, "qa"), "4": (4, "ready_to_merge"), "5": (5, None), "6": (6, None), "merged": (5, None), "released": (6, None), "7": (5, None), "8": (6, None), 3: (3, "qa"), 5: (5, None)}
        for step, (st, sub) in want.items():
            m = kv_ledger.plan_move(row(2, numbering=2), "1", step)
            self.assertEqual((m["to"], m["sub"], m["changed"]), (st, sub, True), step)
            self.assertEqual(m["new"]["stage"], st)
            self.assertEqual(m["new"]["stage_numbering"], 2)
            self.assertEqual(m["new"].get("sub_state"), sub)
            self.assertEqual(kv_ledger.engine_view(m["new"])[0], int(str(step)) if str(step).isdigit() and int(str(step)) < 7 else {"merged": 5, "released": 6, "7": 5, "8": 6}[str(step)])
        # never the old numbers 6 for ready to merge, 7 or 8 for merged / released
        for step, bad in (("4", 6), ("5", 7), ("6", 8)):
            self.assertNotEqual(kv_ledger.plan_move(row(2, numbering=2), "1", step)["new"]["stage"], bad)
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
            for step, (st, sub) in {"3": (3, "qa"), "4": (6, "ready_to_merge"), "5": (7, None), "6": (8, None), "merged": (7, None), "released": (8, None), "7": (7, None), "8": (8, None)}.items():
                m = kv_ledger.plan_move(row(2, numbering=num), "1", step)
                self.assertEqual((m["to"], m["sub"]), (st, sub), (num, step))
                self.assertEqual(m["new"].get("stage_numbering", "absent"), num)      # the marker is neither added nor changed
        m = kv_ledger.plan_move(row(5, "qa"), "1", "4R")
        self.assertEqual((m["new"]["stage"], m["new"]["sub_state"]), (5, "rework"))
        self.assertEqual(kv_ledger.plan_for_row(row(4), 5), kv_ledger.KVLedger.plan(5, 4))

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
        kvl = kv_ledger.KVLedger(FakeBucket({"1": row(4, "ready_to_merge", numbering=2, pr=3)}), g, by="t", loop=asyncio.new_event_loop())
        res = kvl.move("1", "5", "cmd", "why", apply=True)
        self.assertEqual((res["frm"], res["to"], res["applied"], res["rev"]), (4, 5, True, 8))
        (key, new, kw), = g.writes
        self.assertEqual((key, new["stage"], new["stage_numbering"], new["pr"], "sub_state" in new, kw["mode"], kw["last"]), ("1", 5, 2, 3, False, "update", 7))
        g2 = FakeGuard()
        kvl2 = kv_ledger.KVLedger(FakeBucket({"1": row(2)}), g2, by="t", loop=asyncio.new_event_loop())
        kvl2.move("1", "5", "cmd", "why", apply=True)
        self.assertEqual((g2.writes[0][1]["stage"], "stage_numbering" in g2.writes[0][1]), (7, False))
        kvl.move("1", "5", "cmd", "why", apply=False)
        self.assertEqual(len(g.writes), 1)      # a dry run writes nothing


class Sites(unittest.TestCase):
    def test_back_move_plans_a_numbering_2_row_with_the_new_numbers(self):
        p = back_move.plan_kv("1", row(3, "qa", numbering=2), "4", done_check="c")      # forward by engine stage, with the done-check
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, 4, "ready_to_merge"))
        p = back_move.plan_kv("1", row(3, "qa", numbering=2), "4")
        self.assertEqual(p["code"], 2)
        self.assertIn("--done-check", p["lines"][0])
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "4R")
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["sub"]), (0, 4, "rework"))
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "5", done_check="c")
        self.assertEqual((p["code"], p["move"]["to"]), (0, 5))
        p = back_move.plan_kv("1", row(4, "ready_to_merge", numbering=2), "4")      # the same engine stage: no forward move, no done-check asked
        self.assertEqual((p["code"], p["move"]), (0, None))
        p = back_move.plan_kv("1", row(5, numbering=2), "5", done_check="c")
        self.assertEqual((p["code"], p["move"]), (0, None))
        p = back_move.plan_kv("1", row(4, "ready_to_merge"), "5", done_check="c")      # no marker: the old number
        self.assertEqual((p["code"], p["move"]["to"]), (0, 7))

    def test_seed_stage_and_cutover_write_a_numbering_2_row_by_the_one_function(self):
        rows = {"1": row(0, numbering=2), "2": row(0)}
        items = {"1": {"status": "5 Merged"}, "2": {"status": "5 Merged"}}      # a board status that maps straight to engine stage 5
        code, out, todo = seed_stage.decide_kv(rows, items, {}, {})
        self.assertEqual([(m["ticket"], m["to"]) for m in out["moves"]], [("1", 5), ("2", 7)])      # the numbering 2 row is planned with 5, the unmarked one with 7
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
        self.assertEqual(hits.get("KVLedger.plan("), ["engine/bifrost/kv_ledger.py"])
        # a stage is written by KVLedger.move only; the other guard.write callers set one named field (gh_state, read_record, live_gates), never `stage`; a new caller must be read before it joins this list
        w = []
        for base in ("engine/bifrost", "tools"):
            for f in sorted(os.listdir(os.path.join(ROOT, base))):
                if f.endswith(".py") and re.search(r"guard\.write\(", open(os.path.join(ROOT, base, f)).read()):
                    w.append(base + "/" + f)
        self.assertEqual(w, ["engine/bifrost/gh_state_writer.py", "engine/bifrost/kv_ledger.py", "engine/bifrost/live_gates.py", "engine/bifrost/read_record.py"])


if __name__ == "__main__":
    unittest.main()
