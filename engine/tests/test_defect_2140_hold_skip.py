"""Defect 2140 (HOLD-SKIP): tools/ready_fix_tick.py must not move a stage-0 row whose KV field `hold` is set. Fake KV and fake Dum-E only: no ~/wo/state, no network."""
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import ready_fix_tick as tick  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, clean_env  # noqa: E402
from test_g11_v1_ready_fix_move import apply, rig  # noqa: E402


def with_row(r, **fields):
    row, ver = r.items.b.d["7"]
    r.items.b.d["7"] = (dict(row, **fields), ver)


def dry(r):
    with clean_env():
        return r.run(["--kv"])


class HoldSkip(unittest.TestCase):
    def test_a_held_stage_0_row_is_not_moved_live(self):
        for hold in (True, "waiting for the owner", 1):
            r = rig(verdict=CURRENT)
            with_row(r, hold=hold)
            rc, out = apply(r)
            self.assertEqual(r.dume.moves(), [], (hold, out))
            self.assertEqual(r.kv_writes(), [], (hold, out))
            self.assertTrue(any("held: skipped" in x and " 7" in x for x in out), out)
            self.assertIn("moves=0", out[-1])
            self.assertEqual(rc, 0, out)      # held is not an error

    def test_a_held_stage_0_row_is_not_listed_as_a_move_dry(self):
        r = rig(verdict=CURRENT)
        with_row(r, hold=True)
        rc, out = dry(r)
        self.assertFalse(any(x.startswith("WOULD move 7") for x in out), out)
        self.assertTrue(any("held: skipped" in x for x in out), out)
        self.assertIn("moves=0", out[-1])
        self.assertEqual(rc, 0, out)

    def test_an_unheld_stamped_row_still_moves_0_to_1(self):
        for fields in ({}, {"hold": None}, {"hold": False}, {"hold": ""}):
            r = rig(verdict=CURRENT)
            with_row(r, **fields)
            rc, out = apply(r)
            self.assertEqual(len(r.dume.moves()), 1, (fields, out))
            self.assertIn("move 7: move to Ready", out)
            self.assertFalse(any("held: skipped" in x for x in out), out)
            r2 = rig(verdict=CURRENT)
            with_row(r2, **fields)
            self.assertTrue(any(x.startswith("WOULD move 7") for x in dry(r2)[1]))

    def test_a_row_that_is_not_a_dict_is_not_checked_and_not_moved(self):
        tickets, nc = tick.gather({"7": "oops"}, lambda t: {"body": "x"}, None)
        self.assertEqual(tickets, {})
        self.assertEqual(len(nc), 1, nc)
        self.assertTrue(nc[0].startswith("NOT CHECKED: ticket 7"), nc)

    def test_gather_leaves_a_held_row_out_and_names_it(self):
        row = {"stage": 0, "stage_numbering": 2, "owner": "a", "hold": True}
        skipped = []
        tickets, nc = tick.gather({"7": row, "8": dict(row, hold=None)}, lambda t: {"body": "b", "state": "open"}, None, skipped)
        self.assertEqual(sorted(tickets), ["8"])
        self.assertEqual(nc, [])
        self.assertEqual(skipped, ["7"])

    def test_a_held_stage_1_row_is_still_gathered_the_skip_is_stage_0_only(self):
        row = {"stage": 1, "stage_numbering": 2, "owner": "a", "hold": True}
        skipped = []
        tickets, nc = tick.gather({"7": row}, lambda t: {"body": "b", "state": "open"}, None, skipped)
        self.assertEqual((sorted(tickets), nc, skipped), (["7"], [], []))


if __name__ == "__main__":
    unittest.main()
