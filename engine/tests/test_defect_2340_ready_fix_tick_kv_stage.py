"""Row 2340: the EXISTING tools/ready_fix_tick.py, on --apply, also writes the KV row stage 0 -> 1 when it moves a ticket to Ready on the board (before: one project.field.set only, the card said Ready and the KV row stayed stage 0, pickup_queue found no ready row; row 2338, 15-12). No new tick.
The KV write is kvl.move(ticket, "1", ...) of the real KVLedger over a fake bucket and guard: ONE Dum-E ledger.correct request (the fake stage sender stands in for the queue), compare-and-set on the revision read, the row's own ready_hash. Fakes only: no network, no live KV."""
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import kvfake_merge as fk  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
from test_g11_ready_fix_tick import CURRENT, clean_env  # noqa: E402
from test_g11_v1_ready_fix_move import rig, apply  # noqa: E402
import ready_fix_tick as tick  # noqa: E402

from bifrost import ready  # noqa: E402
from test_ready_fix_live import GOOD  # noqa: E402

HASH = ready.five_items_hash(GOOD)      # the stored hash a passing ticket has (the driver moves only a ticket whose stored hash matches the body)
ROW = {"stage": 0, "stage_numbering": 2, "owner": "owner-a", "ready_hash": HASH}


def kv_rig(row=ROW, **k):
    r = rig(**k)
    r.items = fk.kvl({"7": dict(row)})
    r.items.close = lambda: None      # the tool closes its handles after a sweep; the test reads the same ledger again
    return r


def kv_row(r):
    return r.items.get("7")[0]


def requests(r):
    return r.items.stage_sender.requests


class KvStage(unittest.TestCase):
    def test_the_move_to_ready_also_writes_the_kv_stage_0_to_1(self):      # AP1
        r = kv_rig()
        rc, out = apply(r)
        self.assertEqual(len(r.dume.moves()), 1, out)      # the board op, as before
        self.assertEqual(kv_row(r)["stage"], 1, out)
        self.assertEqual(kv_row(r)["ready_hash"], HASH)
        reqs = requests(r)
        self.assertEqual(len(reqs), 1, reqs)
        self.assertEqual((reqs[0]["op"], reqs[0]["row"], reqs[0]["payload"]["stage"]), ("ledger.correct", "7", 1))
        self.assertIn("move 7: move to Ready", out)
        self.assertEqual(rc, 0, out)

    def test_a_row_already_at_stage_1_is_not_moved_again_and_a_second_sweep_writes_nothing(self):      # AP2 (repeat sweep) and AP3 (stage 1 row)
        r = kv_rig()
        apply(r)
        rc2, out2 = apply(r)
        self.assertEqual(len(requests(r)), 1, out2)
        self.assertEqual(len(r.dume.moves()), 1, out2)
        self.assertEqual(rc2, 0, out2)

    def test_a_queue_that_cannot_be_reached_is_not_checked_and_the_next_sweep_finishes_it(self):      # AP4
        r = kv_rig()
        r.items.stage_sender.raises = kv_ledger.QueueUnreachable()
        rc, out = apply(r)
        self.assertEqual(kv_row(r)["stage"], 0)
        self.assertFalse(any(x.startswith("move 7") for x in out), out)
        self.assertTrue(any("not_checked: 7" in x for x in out), out)
        self.assertEqual(rc, 1, out)
        r.items.stage_sender.raises = None
        rc2, out2 = apply(r)      # the board op repeats (same Dum-E key = noop), the KV write goes through
        self.assertEqual(len(set(r.dume.keys)), 1, r.dume.keys)
        self.assertEqual(kv_row(r)["stage"], 1, out2)
        self.assertEqual(rc2, 0, out2)

    def test_a_row_with_no_ready_hash_is_refused_not_forced(self):      # AP5: kvl.move refuses a hashless stage 1 (row 2316); the tool does not pass allow_hashless
        r = kv_rig(row={"stage": 0, "stage_numbering": 2, "owner": "owner-a"})
        rc, out = apply(r)
        self.assertEqual(kv_row(r)["stage"], 0)
        self.assertEqual(requests(r), [])
        self.assertTrue(any("not_checked: 7" in x and "ready_hash" in x for x in out), out)
        self.assertEqual(rc, 1, out)

    def test_a_dry_run_writes_nothing_to_the_kv(self):      # AP6
        r = kv_rig()
        with clean_env():
            rc, out = r.run(["--kv"] + r.board_args)
        self.assertEqual(requests(r), [])
        self.assertEqual(kv_row(r)["stage"], 0)
        self.assertTrue(any(x.startswith("WOULD move 7") for x in out), out)

    def test_the_apply_handle_carries_the_dume_stage_sender_and_there_is_no_second_tick(self):      # AP7: open_kv(dume) builds the ITEMS handle with the build_progress_tick sender; tools/ has no new tick file for the move
        import unittest.mock as mock
        seen = {}
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: seen.setdefault("s", stage_sender) or object()), \
                mock.patch.object(kv_ledger, "open_issuebody", lambda by, wo_dir=None, stage_sender=None: object()):
            tick.open_kv(None)
            self.assertIsNone(seen["s"])
            seen.clear()
            tick.open_kv(lambda *a, **k: {"status": "done"})
            self.assertTrue(callable(seen["s"]))
        self.assertEqual(sorted(f for f in os.listdir(HERE.parent.parent / "tools") if "ready_fix" in f and f.endswith(".py")), ["ready_fix_tick.py"])


if __name__ == "__main__":
    unittest.main()
