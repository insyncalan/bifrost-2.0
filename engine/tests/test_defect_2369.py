"""Row 2369: the EXISTING tools/ready_fix_tick.py gives a stage-0 row with NO owner the owner from the board card Team (items file key `team`) before the move to Ready: owner, ready_hash, stage, board. A row that has an owner keeps it. No usable Team = NOT CHECKED, nothing written, the row stays at stage 0. Every handle is a fake (the rig of rows 2340 and 2349)."""
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from test_defect_2340_ready_fix_kv_stage import HASH, kv_rig, kv_row, requests  # noqa: E402
from test_defect_2349_ready_hash_first import HASHLESS, timeline  # noqa: E402
from test_g11_ready_fix_tick import clean_env  # noqa: E402
from test_g11_v1_ready_fix_move import apply  # noqa: E402
import ready_fix_tick as tick  # noqa: E402

NOOWNER = {"stage": 0, "stage_numbering": 2}


def set_team(r, **card):
    """put the card Team (or none) on the one board card of ticket 7"""
    p = Path(r.tmp, "items.json")
    items = json.loads(p.read_text())
    items[0].update(card)
    p.write_text(json.dumps(items))


def owner_timeline(r):
    """-> shared list: 'owner' (guard.write cmd ready_fix.owner), 'hash', 'stage', 'board', in the order they happen."""
    line = timeline(r)
    guard = r.items.guard
    real = guard.write

    def write(*a, **k):
        if k.get("cmd") == tick.OWNER_CMD:
            line.append("owner")
        return real(*a, **k)
    r.items.guard = type("G", (), {"write": staticmethod(write), "__getattr__": lambda s, n: getattr(guard, n)})()
    return line


class OwnerFromTeam(unittest.TestCase):
    def test_the_card_team_becomes_the_row_owner_before_the_move(self):      # AP1
        r = kv_rig(row=NOOWNER)
        set_team(r, team="Parker")
        line = owner_timeline(r)
        rc, out = apply(r)
        self.assertEqual(line, ["owner", "hash", "stage", "board"], out)
        row = kv_row(r)
        self.assertEqual((row.get("owner"), row["stage"], row["ready_hash"]), ("parker", 1, HASH), out)
        self.assertEqual(rc, 0, out)

    def test_an_existing_owner_is_never_changed(self):      # AP2
        r = kv_rig(row=dict(HASHLESS, owner="Cap"))
        set_team(r, team="Parker")
        line = owner_timeline(r)
        rc, out = apply(r)
        self.assertNotIn("owner", line, out)
        self.assertEqual((kv_row(r)["owner"], kv_row(r)["stage"]), ("Cap", 1), out)

    def test_no_usable_team_is_not_checked_and_the_row_is_not_moved(self):      # AP3: no card team key, empty, not one roster name
        for card in ({}, {"team": ""}, {"team": "   "}, {"team": "Nobody"}, {"team": "Parker Cap"}, {"team": None}):
            r = kv_rig(row=NOOWNER)
            set_team(r, **card)
            rc, out = apply(r)
            self.assertEqual((r.dume.moves(), requests(r), kv_row(r)), ([], [], NOOWNER), (card, out))
            self.assertTrue(any("not_checked: 7 the move was not made: NoTeam: NOT CHECKED: ticket 7 has no owner and no usable board Team" in x for x in out), (card, out))
            self.assertEqual(rc, 1, (card, out))      # NOT CHECKED, not a failed KV write (exit 2)

    def test_a_failed_owner_write_stops_everything_after_it(self):      # AP4: the guard refuses (row changed since the read, or down)
        r = kv_rig(row=NOOWNER)
        set_team(r, team="Parker")
        line = timeline(r)
        guard = r.items.guard
        r.items.guard = type("G", (), {"write": staticmethod(lambda *a, **k: (_ for _ in ()).throw(OSError("changed"))), "__getattr__": lambda s, n: getattr(guard, n)})()
        rc, out = apply(r)
        self.assertEqual((line, r.dume.moves(), requests(r), kv_row(r)), ([], [], [], NOOWNER), out)
        self.assertTrue(any("the owner parker was not written" in x for x in out), out)
        self.assertEqual(rc, 2, out)

    def test_a_dry_run_writes_nothing(self):      # AP5
        r = kv_rig(row=NOOWNER)
        set_team(r, team="parker")
        with clean_env():
            rc, out = r.run(["--kv"] + r.board_args)
        self.assertEqual((requests(r), r.dume.moves(), kv_row(r)), ([], [], NOOWNER), out)
        self.assertEqual(len([x for x in out if x.startswith("WOULD set owner 7: parker")]), 1, out)
        r = kv_rig(row=NOOWNER)
        with clean_env():
            rc, out = r.run(["--kv"] + r.board_args)
        self.assertEqual(kv_row(r), NOOWNER, out)
        self.assertTrue(any("NOT CHECKED: ticket 7 has no owner and no usable board Team" in x for x in out), out)

    def test_the_board_team_is_only_read(self):      # AP6 (pin): no Team write op; the items file is unchanged
        r = kv_rig(row=NOOWNER)
        set_team(r, team="Parker")
        before = Path(r.tmp, "items.json").read_text()
        apply(r)
        self.assertEqual(Path(r.tmp, "items.json").read_text(), before)
        self.assertEqual([c for c in r.dume.calls if c[0] == "project.field.set" and c[1].get("field_id") != 4242], [])
        src = (HERE.parent.parent / "tools" / "ready_fix_tick.py").read_text()
        self.assertNotIn("team=", src.replace("teams=", ""))

    def test_owner_plan_is_pure(self):
        self.assertEqual(tick.owner_plan({"owner": " "}, "Stark", 7), ("set", "stark"))
        self.assertEqual(tick.owner_plan({"owner": None}, "wanda", 7), ("set", "wanda"))
        self.assertEqual(tick.owner_plan({"owner": "x"}, "Stark", 7), ("keep", None))
        self.assertEqual(tick.owner_plan({}, 5, 7)[0], "nc")


if __name__ == "__main__":
    unittest.main()
