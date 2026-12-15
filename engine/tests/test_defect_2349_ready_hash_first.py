"""Row 2349: the EXISTING tools/ready_fix_tick.py moves a stage-0 row to Ready in this order: the row's ready_hash (the existing ready_fix_live restamp writer), then the KV stage 0 -> 1, then the board op.
A failed KV step sends no board op; a failed board op leaves the KV at stage 1 (NOT CHECKED, exit 2). Every handle is a fake (the rig of rows 1969 and 2340)."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
from bifrost import kv_ledger, ready  # noqa: E402
from test_defect_2340_ready_fix_kv_stage import HASH, ROW, kv_rig, kv_row, requests  # noqa: E402
from test_g11_v1_ready_fix_move import apply  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, NONE_STAMP  # noqa: E402
from test_ready_fix_live import GOOD  # noqa: E402

HASHLESS = {"stage": 0, "stage_numbering": 2, "owner": "owner-a"}


class Log(list):
    """a list that tells a shared timeline what was appended (the order of the three writes)"""

    def __init__(self, line, name, only=None):
        super().__init__()
        self.line, self.name, self.only = line, name, only

    def append(self, x):
        super().append(x)
        if self.only is None or self.only(x):
            self.line.append(self.name)


def timeline(r):
    """-> the shared list: 'hash' (the restamp write), 'stage' (the ledger.correct request), 'board' (the project.field.set)."""
    line = []
    guard = r.items.guard
    real = guard.write

    def write(*a, **k):
        if k.get("cmd") == "ready_fix.restamp":
            line.append("hash")
        return real(*a, **k)
    r.items.guard = type("G", (), {"write": staticmethod(write), "__getattr__": lambda s, n: getattr(guard, n)})()
    r.items.stage_sender.requests = Log(line, "stage")
    r.dume.calls = Log(line, "board", only=lambda c: c[0] == "project.field.set")
    return line


class HashFirst(unittest.TestCase):
    def test_a_hashless_clean_row_gets_hash_then_stage_then_board(self):      # AP1
        r = kv_rig(row=HASHLESS)
        line = timeline(r)
        rc, out = apply(r)
        self.assertEqual(line, ["hash", "stage", "board"], out)
        self.assertEqual(kv_row(r)["stage"], 1, out)
        self.assertEqual(rc, 0, out)

    def test_the_stored_hash_is_the_five_items_hash_of_the_judged_body(self):      # AP2
        r = kv_rig(row=HASHLESS)
        rc, out = apply(r)
        self.assertEqual(kv_row(r).get("ready_hash"), ready.five_items_hash(GOOD), out)
        self.assertEqual(kv_row(r).get("ready_hash"), HASH)

    def test_a_failed_kv_write_sends_no_board_op(self):      # AP3: the stage write fails (queue down) or the hash write fails (the guard raises)
        r = kv_rig(row=HASHLESS)
        r.items.stage_sender.raises = kv_ledger.QueueUnreachable()
        rc, out = apply(r)
        self.assertEqual((r.dume.moves(), kv_row(r)["stage"]), ([], 0), out)
        self.assertTrue(any("not_checked: 7" in x for x in out), out)
        self.assertEqual(rc, 2, out)
        r = kv_rig(row=HASHLESS)
        r.items.guard = type("G", (), {"write": staticmethod(lambda *a, **k: (_ for _ in ()).throw(OSError("down"))), "__getattr__": lambda s, n: None})()
        rc, out = apply(r)
        self.assertEqual((r.dume.moves(), requests(r)), ([], []), out)
        self.assertEqual(rc, 2, out)
        self.assertTrue(any("not_checked: 7" in x for x in out), out)

    def test_a_failed_board_op_after_the_kv_write_keeps_stage_1_and_says_not_checked(self):      # AP4: no rollback
        for mode in ("failed", "error", "raise"):
            r = kv_rig(row=HASHLESS, board_mode=mode)
            rc, out = apply(r)
            self.assertEqual(kv_row(r)["stage"], 1, (mode, out))
            self.assertEqual(kv_row(r)["ready_hash"], HASH, (mode, out))
            self.assertEqual(len([x for x in out if x.startswith("not_checked: 7")]), 1, (mode, out))
            self.assertEqual(rc, 2, (mode, out))

    def test_a_lint_failed_or_stale_stamp_row_writes_nothing(self):      # AP5 (pin, passes before and after)
        for verdict in (NONE_STAMP, {"pass": True, "codes": [], "stamp": "stale"}, {"pass": False, "codes": [], "stamp": "current"}):
            r = kv_rig(row=HASHLESS, verdict=verdict)
            rc, out = apply(r)
            self.assertEqual((r.dume.moves(), requests(r), kv_row(r)), ([], [], HASHLESS), (verdict, out))

    def test_a_repeat_sweep_and_a_row_already_past_stage_0_write_nothing(self):      # AP6 (pin, passes before and after)
        r = kv_rig(row=ROW)
        apply(r)
        n_req, n_board = len(requests(r)), len(r.dume.moves())
        rc2, out2 = apply(r)
        self.assertEqual((len(requests(r)), len(r.dume.moves())), (n_req, n_board), out2)
        self.assertEqual(rc2, 0, out2)
        for stage in (1, 2, 3):
            r = kv_rig(row=dict(ROW, stage=stage))
            apply(r)
            self.assertEqual((requests(r), r.dume.moves(), kv_row(r)["stage"]), ([], [], stage), stage)


if __name__ == "__main__":
    unittest.main()
