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
import shadow_daily  # noqa: E402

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
    def test_a_good_board_move_writes_kv_stage_0_to_1(self):      # AP1: written once, read back as stage 1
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

    def test_a_failed_board_move_writes_no_kv_stage(self):      # row 2349 changed ONLY the asserts (name kept; the new intent is test_a_failed_board_op_after_the_kv_write_keeps_stage_1_and_says_not_checked in the 2349 file): the KV is written FIRST, so a failed board op leaves it at stage 1: 1 KV request, the NOT CHECKED line, exit 2
        for mode in ("failed", "error", "raise"):
            r = kv_rig(board_mode=mode)
            rc, out = apply(r)
            self.assertEqual((len(requests(r)), kv_row(r)["stage"]), (1, 1), (mode, out))
            self.assertTrue(any("not_checked: 7" in x for x in out), (mode, out))
            self.assertEqual(rc, 2, (mode, out))

    def test_a_row_not_at_stage_0_is_not_written(self):      # AP4: a row at stage 2 is not swept for the move: 0 board ops, 0 KV requests, the row unchanged
        r = kv_rig(row=dict(ROW, stage=2))
        rc, out = apply(r)
        self.assertEqual((requests(r), r.dume.moves(), kv_row(r)["stage"]), ([], [], 2), out)

    def test_a_repeat_sweep_writes_nothing_new(self):      # AP5: the second sweep (the row is at 1 now): 0 new KV requests, 0 new board ops
        r = kv_rig()
        apply(r)
        rc2, out2 = apply(r)
        self.assertEqual(len(requests(r)), 1, out2)
        self.assertEqual(len(r.dume.moves()), 1, out2)
        self.assertEqual(rc2, 0, out2)

    def test_a_queue_that_cannot_be_reached_is_not_checked_exit_2_and_the_next_sweep_finishes_it(self):      # failure after a good board move
        r = kv_rig()
        r.items.stage_sender.raises = kv_ledger.QueueUnreachable()
        rc, out = apply(r)
        self.assertEqual(kv_row(r)["stage"], 0)
        self.assertFalse(any(x.startswith("move 7") for x in out), out)
        self.assertTrue(any("not_checked: 7" in x for x in out), out)
        self.assertEqual(rc, 2, out)      # ticket AP3: a failed KV write is exit 2
        r.items.stage_sender.raises = None
        rc2, out2 = apply(r)      # the board op repeats (same Dum-E key = noop), the KV write goes through
        self.assertEqual(len(set(r.dume.keys)), 1, r.dume.keys)
        self.assertEqual(kv_row(r)["stage"], 1, out2)
        self.assertEqual(rc2, 0, out2)

    def test_a_row_without_ready_hash_is_not_moved_to_1(self):      # row 2349 changed ONLY the asserts (name kept; the new intent is test_a_hashless_clean_row_gets_hash_then_stage_then_board in the 2349 file): the tool still never passes allow_hashless; it writes the row's ready_hash first (restamp), then the stage 1
        r = kv_rig(row={"stage": 0, "stage_numbering": 2, "owner": "owner-a"})
        rc, out = apply(r)
        self.assertEqual(kv_row(r)["stage"], 1)
        self.assertEqual(kv_row(r)["ready_hash"], HASH)
        self.assertEqual(len(requests(r)), 1)
        self.assertEqual(rc, 0, out)

    def test_a_row_that_moved_on_since_the_sweep_read_it_is_not_moved_back(self):      # Hawkeye note 3: kv_move re-reads the row; stage 2 (or 1) is 0 writes
        for stage in (1, 2, 3):
            r = kv_rig(row=dict(ROW, stage=stage))
            tick.kv_move(r.items, "7")
            self.assertEqual((requests(r), kv_row(r)["stage"]), ([], stage))

    def test_a_dry_run_writes_nothing_to_the_kv(self):      # pin (passes before and after)
        r = kv_rig()
        with clean_env():
            rc, out = r.run(["--kv"] + r.board_args)
        self.assertEqual(requests(r), [])
        self.assertEqual(kv_row(r)["stage"], 0)
        self.assertTrue(any(x.startswith("WOULD move 7") for x in out), out)

    def test_the_apply_handle_carries_the_dume_stage_sender_and_there_is_no_second_tick(self):      # open_kv(dume) builds the ITEMS handle with the build_progress_tick sender; tools/ has no new tick file for the move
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

    def test_the_legacy_call_without_kvl_makes_the_board_move_only(self):      # PR 1319 note: make_move(dume, a) (test_g11_v1_n4_board_read) keeps working; only the cron path passes kvl
        import json
        import tempfile
        import types
        calls = []
        def dume(op, repo, target, payload, requester, key, reason, wait=90):
            calls.append(op)
            return {"status": "done"}
        with tempfile.TemporaryDirectory() as d:
            bj, op = os.path.join(d, "items.json"), os.path.join(d, "options.json")
            Path(bj).write_text(json.dumps([{"id": "PVTI_7", "type": "Issue", "content": {"number": 7, "repository": shadow_daily.PLAN_REPO}}]))
            Path(op).write_text(json.dumps({"status": {"1 Ready for Build": "OPT_1"}}))
            a = types.SimpleNamespace(status_field=4242, board_json=bj, options=op, requester="r", wait=1)
            tick.make_move(dume, a)(7)
        self.assertEqual(calls, ["project.field.set"])


if __name__ == "__main__":
    unittest.main()
