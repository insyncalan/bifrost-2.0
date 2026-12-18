"""Row 2390: tools/ready_fix_tick.py sets the owner from the board card Team on a row that is ALREADY at stage 1 with no owner (the move to Ready, where the owner step lived, is never reached again for it). Stage 0 stays the move's own step, an owner is never overwritten, no usable Team is NOT CHECKED and nothing is guessed, a second tick writes nothing more."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from test_defect_2340_ready_fix_kv_stage import HASH, kv_rig, kv_row  # noqa: E402
from test_defect_2369 import owner_timeline, set_team  # noqa: E402
from test_g11_ready_fix_tick import clean_env  # noqa: E402
from test_g11_v1_ready_fix_move import apply  # noqa: E402

STAGE1 = {"stage": 1, "stage_numbering": 2, "ready_hash": HASH}


class Backfill(unittest.TestCase):
    def test_stage1_empty_owner_gets_card_team(self):      # AP1
        r = kv_rig(row=STAGE1)
        set_team(r, team="Stark")
        line = owner_timeline(r)
        rc, out = apply(r)
        self.assertEqual(line, ["owner"], out)
        self.assertEqual((kv_row(r).get("owner"), kv_row(r)["stage"]), ("stark", 1), out)
        self.assertEqual(len([x for x in out if x.startswith("owner 7: stark")]), 1, out)
        self.assertEqual(rc, 0, out)

    def test_stage1_no_team_logged_not_checked(self):      # AP2: no key, empty, not a roster name: one line, no write
        for card in ({}, {"team": ""}, {"team": "Nobody"}, {"team": None}):
            r = kv_rig(row=STAGE1)
            set_team(r, **card)
            line = owner_timeline(r)
            rc, out = apply(r)
            self.assertEqual((line, kv_row(r)), ([], STAGE1), (card, out))
            self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 7 is at stage 1 with no owner and no usable board Team")]), 1, (card, out))
            self.assertEqual(rc, 1, (card, out))

    def test_stage1_existing_owner_never_overwritten(self):      # AP3
        r = kv_rig(row=dict(STAGE1, owner="Cap"))
        set_team(r, team="Stark")
        line = owner_timeline(r)
        rc, out = apply(r)
        self.assertEqual((line, kv_row(r)["owner"]), ([], "Cap"), out)

    def test_stage0_row_not_backfilled(self):      # the move to Ready keeps that step: the backfill itself says nothing for stage 0
        import ready_fix_tick as tick
        lines, nc, written = tick.backfill_owners({"7": {"stage": 0, "stage_numbering": 2}}, {"7": "Stark"}, None, False)
        self.assertEqual((lines, nc, written), ([], [], []))

    def test_second_tick_no_second_write(self):
        r = kv_rig(row=STAGE1)
        set_team(r, team="Stark")
        line = owner_timeline(r)
        apply(r)
        rc, out = apply(r)
        self.assertEqual(line, ["owner"], out)
        self.assertEqual(rc, 0, out)

    def test_a_dry_run_writes_nothing(self):
        r = kv_rig(row=STAGE1)
        set_team(r, team="Stark")
        line = owner_timeline(r)
        with clean_env():
            rc, out = r.run(["--kv"] + r.board_args)
        self.assertEqual((line, kv_row(r)), ([], STAGE1), out)
        self.assertEqual(len([x for x in out if x.startswith("WOULD set owner 7: stark")]), 1, out)

    def test_a_refused_write_is_not_checked_not_a_pass(self):
        r = kv_rig(row=STAGE1)
        set_team(r, team="Stark")
        guard = r.items.guard
        r.items.guard = type("G", (), {"write": staticmethod(lambda *a, **k: (_ for _ in ()).throw(OSError("changed"))), "__getattr__": lambda s, n: getattr(guard, n)})()
        rc, out = apply(r)
        self.assertEqual(kv_row(r), STAGE1, out)
        self.assertTrue(any("the owner stark was not written" in x for x in out), out)
        self.assertEqual(rc, 1, out)


if __name__ == "__main__":
    unittest.main()
