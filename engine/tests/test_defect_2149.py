"""Defect 2149: one shared reading of 'is this row held' (engine/bifrost/held_row.py), used by tools/ready_fix_tick.py for a stage-0 row. Fake KV and fake Dum-E only: no ~/wo/state, no network."""
import importlib
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / "tools"))
import queue_tick  # noqa: E402
import ready_fix_tick as tick  # noqa: E402
import rework_tick  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, clean_env  # noqa: E402
from test_g11_v1_ready_fix_move import apply, rig  # noqa: E402

FALSE_WORDS = ("0", "false", "no")


def with_row(r, **fields):
    row, ver = r.items.b.d["7"]
    r.items.b.d["7"] = (dict(row, **fields), ver)


def dry(r):
    with clean_env():
        return r.run(["--kv"])


def live(fields):
    r = rig(verdict=CURRENT)
    with_row(r, **fields)
    rc, out = apply(r)
    return r, rc, out


class Held(unittest.TestCase):
    def test_one_shared_held_reading(self):
        held_row = importlib.import_module("bifrost.held_row")
        for row in ({"hold": "Stark"}, {"stopped": {"by": "x"}}, {"work": "hold"}, {"hold_why": {"by": "x", "reason": "y"}}, {"hold_reason": "waiting"}):
            self.assertTrue(held_row.is_held(row), row)
        for row in ({}, {"hold": None}, {"hold": False}, {"hold": ""}, {"work": "active"}, {"hold_why": ""}):
            self.assertFalse(held_row.is_held(row), row)
        for v in (" ", "0", "false", "No", "FALSE"):
            self.assertEqual(held_row.reading({"hold": v})[0], "unreadable", v)
            self.assertFalse(held_row.is_held({"hold": v}), v)
        # the three call sites read the one module
        self.assertIs(tick.held_row, held_row)
        self.assertIs(queue_tick.held_row, held_row)
        self.assertIs(rework_tick.held_row, held_row)

    def test_blank_and_false_word_holds_are_not_checked(self):
        for v in (" ", *FALSE_WORDS):
            r, rc, out = live({"hold": v})
            self.assertEqual(r.dume.moves(), [], (v, out))
            self.assertEqual(r.kv_writes(), [], (v, out))
            self.assertTrue(any(x.startswith("NOT CHECKED") and " 7" in x and "hold" in x for x in out), (v, out))
            self.assertFalse(any("held: skipped" in x for x in out), (v, out))
            self.assertIn("moves=0", out[-1])
        skipped = []
        tickets, nc = tick.gather({"7": {"hold": "0"}}, lambda t: {"body": "x"}, None, skipped)
        self.assertEqual((tickets, skipped, len(nc)), ({}, [], 1), nc)

    def test_stopped_alone_holds_the_row(self):
        r, rc, out = live({"stopped": {"by": "x", "at": 1}})
        self.assertEqual(r.dume.moves(), [], out)
        self.assertEqual(r.kv_writes(), [], out)
        self.assertTrue(any("held: skipped" in x and " 7" in x for x in out), out)
        self.assertIn("moves=0", out[-1])
        self.assertEqual(rc, 0, out)

    def test_work_hold_and_hold_why_hold_the_row(self):
        for fields in ({"work": "hold"}, {"hold_why": {"by": "x", "reason": "y"}}, {"hold_reason": "waiting"}):
            r, rc, out = live(fields)
            self.assertEqual(r.dume.moves(), [], (fields, out))
            self.assertTrue(any("held: skipped" in x and " 7" in x for x in out), (fields, out))
            self.assertIn("moves=0", out[-1])
            r2 = rig(verdict=CURRENT)
            with_row(r2, **fields)
            self.assertFalse(any(x.startswith("WOULD move 7") for x in dry(r2)[1]), fields)

    def test_other_ticks_behaviour_is_unchanged(self):
        # queue_tick.held: a truthy hold (even a false word), stopped, work == 'hold'
        for row, want in (({"hold": "0"}, True), ({"hold": " "}, True), ({"hold": "no"}, True), ({"stopped": 1}, True), ({"work": "hold"}, True), ({"hold": ""}, False), ({}, False), ({"hold_why": "x"}, False)):
            self.assertEqual(queue_tick.held(row), want, row)
        # rework_tick.kv_tickets: work is hold for stopped / work == hold / the hold set, never for the hold field alone
        rows = {}
        for i, f in enumerate(({"stopped": 1}, {"work": "hold"}, {"hold": "Stark"}, {}), 1):
            rows[str(i)] = dict({"stage": 4, "stage_numbering": 2, "sub_state": "rework"}, **f)
        t, _ = rework_tick.kv_tickets(rows, {})
        self.assertEqual({k: v["work"] for k, v in t.items()}, {"1": "hold", "2": "hold", "3": "active", "4": "active"})


if __name__ == "__main__":
    unittest.main()
