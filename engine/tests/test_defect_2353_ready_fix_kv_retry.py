"""Row 2353: kv_move in tools/ready_fix_tick.py retries the stage write ONCE when kvl.move refuses with 'changed since the read' (the row's revision moved between the tick's read and its write): re-read, check stage 0 again, move once more.
A second refusal stays NOT CHECKED (exit 2, no board op); every other refusal and a moved row are not retried; no second hash write, no move back. The cause of the revision change is NOT proven (see the PR body). Fakes only (rig of rows 2340/2349)."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import test_defect_2340_ready_fix_kv_stage as g  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
import ready_fix_tick as tick  # noqa: E402

apply, kv_rig, kv_row, requests, ROW = g.apply, g.kv_rig, g.kv_row, g.requests, g.ROW


def bump(r, **changes):
    """another writer touches the row: a new revision (and optional changed fields) between the tick's read and its write"""
    b = r.items.bucket
    row = dict(b.row("7"), body_fetched_at=b.rev + 1, **changes)
    b.rev += 1
    b.d["7"] = (json.dumps(row).encode(), b.rev)


def watch(r, bumps, **changes):
    """wrap kvl.move: the first `bumps` calls are preceded by another writer's change; -> the list of calls"""
    real, calls = r.items.move, []

    def move(*a, **k):
        calls.append(a)
        if len(calls) <= bumps:
            bump(r, **changes)
        return real(*a, **k)
    r.items.move = move
    return calls


class Retry(unittest.TestCase):
    def test_a_row_that_changes_between_read_and_write_is_moved_on_the_retry(self):      # AP1
        r = kv_rig()
        calls = watch(r, 1)
        rc, out = apply(r)
        self.assertEqual(len(calls), 2, out)
        self.assertEqual((kv_row(r)["stage"], len(requests(r)), len(r.dume.moves())), (1, 1, 1), out)      # the refused first write sent no request
        self.assertEqual(rc, 0, out)

    def test_a_second_refusal_is_not_checked_after_one_retry(self):      # AP2
        r = kv_rig()
        calls = watch(r, 5)
        rc, out = apply(r)
        self.assertEqual(len(calls), 2, out)      # exactly one retry
        self.assertEqual((kv_row(r)["stage"], requests(r), r.dume.moves()), (0, [], []), out)
        self.assertTrue(any("not_checked: 7" in x and "changed since the read" in x for x in out), out)
        self.assertEqual(rc, 2, out)

    def test_other_refusals_and_a_moved_row_are_not_retried(self):      # AP3
        r = kv_rig()
        r.items.stage_sender.raises = kv_ledger.QueueUnreachable()
        calls = watch(r, 0)
        rc, out = apply(r)
        self.assertEqual((len(calls), rc), (1, 2), out)
        r = kv_rig(row={"stage": 0, "stage_numbering": 2, "owner": "owner-a"})      # hashless: kvl.move refuses (Refused), called directly
        calls = watch(r, 0)
        with self.assertRaises(kv_ledger.Refused):
            tick.kv_move(r.items, "7")
        self.assertEqual(len(calls), 1)
        r = kv_rig()
        calls = watch(r, 1, stage=2)      # the other writer moved the row on: the re-read finds stage 2
        rc, out = apply(r)
        self.assertEqual(len(calls), 1, out)
        self.assertEqual((requests(r), r.dume.moves()), ([], []), out)      # Wanda review: a row found at stage 2 on the re-read gets NO board op (the board is not moved back)

    def test_the_retry_writes_no_second_hash_and_no_move_back(self):      # AP4
        r = kv_rig()
        writes = []
        real = r.items.guard
        orig = real.write
        real.write = lambda *a, **k: (writes.append(k.get("cmd")), orig(*a, **k))[1]
        watch(r, 1)
        apply(r)
        self.assertEqual([c for c in writes if c == "ready_fix.restamp"], [], writes)      # the row had its hash: none written, and the retry adds none
        r = kv_rig()
        watch(r, 1, stage=1)      # found at stage 1 on the re-read: left as it is
        apply(r)
        self.assertEqual((kv_row(r)["stage"], requests(r), r.dume.moves()), (1, [], []))      # and no board op for it either

    def test_the_good_path_still_sends_one_request(self):      # AP5 (pin)
        r = kv_rig()
        calls = watch(r, 0)
        rc, out = apply(r)
        self.assertEqual((len(calls), len(requests(r)), kv_row(r)["stage"], rc), (1, 1, 1, 0), out)


if __name__ == "__main__":
    unittest.main()
