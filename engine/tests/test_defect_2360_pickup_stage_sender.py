"""Row 2360: tools/pickup_path.py --kv --apply opens its write handle with a Dum-E stage_sender (as build_progress_tick does since row 2328), so the stage move of a passing ticket
(KV stage 1 -> 2) is ONE ledger.correct request and no longer QueueUnreachable (kv_ledger refuses a stage change without a sender, row 2276). A dry run opens with no sender and loads no client.
Fakes only: the tower dume client is a recording function, the KV is the in-memory bucket of kvfake_merge under the real KVLedger; no network, no queue."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import build_progress_tick  # noqa: E402
import pickup_path  # noqa: E402
import ready_fix_tick  # noqa: E402
import kvfake_merge as fk  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402

kv_ledger = fk.kv_ledger


class Rig(unittest.TestCase):
    def setUp(self):
        self.bucket = fk.Bucket({"10": {"stage": 1, "stage_numbering": 2}})
        self.dume_calls, self.reply, self.opened, self.loaded = [], {"status": "done"}, [], []
        self.queue = None

    def dume_send(self, op, repo, target, payload, requester, key, reason="", wait=90, retry_sleep=3):
        self.dume_calls.append({"op": op, "repo": repo, "target": target, "payload": payload, "requester": requester, "key": key, "reason": reason})
        if self.reply.get("status") in ("done", "noop"):
            self.queue(op, target, payload, key, requester, reason)
        return self.reply

    def open_live(self, by, wo_dir=None, stage_sender=None):
        self.opened.append((by, stage_sender))
        kvl = kv_ledger.KVLedger(self.bucket, fk.ledger_guard, by=by, stage_sender=stage_sender)
        self.queue = FakeStageSender()
        self.queue.bind(kvl)
        self.addCleanup(kvl.loop.close)
        return kvl

    def load(self):
        self.loaded.append(1)
        return self.dume_send

    def args(self, apply):
        return SimpleNamespace(db=None, submit=False, controls=None, apply=apply, head="a" * 40, quote="q", actor="relay", when=None, tickets=["10"], repo=".",
                               **{k: None for k in pickup_path.INPUTS})

    def main_kv(self, apply, load=None):
        """main_kv with every outside call stubbed except the open: -> (rc, the KVLedger that run_kv was handed)."""
        seen = {}

        def fake_run_kv(kvl, *a, **kw):      # the one stage move pickup_path's default mover makes, made while the handle is still open
            seen["kvl"] = kvl
            try:
                seen["res"] = kvl.move("10", "2", cmd="pickup", reason="entry check passed", apply=True) if apply else None
            except kv_ledger.NotChecked as e:
                seen["exc"] = e
            return {"rows": []}
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(ready_fix_tick, "load_dume", load or self.load), \
                mock.patch.object(pickup_path.ctl_mod, "pause_view", lambda ctl, name: ("run", [])), \
                mock.patch.object(pickup_path, "_dume_client", lambda: "client"), mock.patch.object(pickup_path, "_dume_readers", lambda: (None, None)), \
                mock.patch.object(pickup_path, "run_kv", fake_run_kv), mock.patch.object(pickup_path, "kv_exit", lambda out: 0), \
                mock.patch("build_results.live_head_reader", lambda **kw: None), mock.patch("sys.stdout", new=__import__("io").StringIO()), \
                mock.patch("sys.stderr", new=__import__("io").StringIO()) as err:
            rc = pickup_path.main_kv(self.args(apply))
        return rc, seen, err.getvalue()


class StageSender(Rig):
    def test_apply_opens_with_a_dume_stage_sender_and_the_move_is_one_ledger_correct(self):
        rc, seen, _ = self.main_kv(True)
        self.assertEqual(rc, 0)
        self.assertEqual([by for by, _s in self.opened], ["pickup-path"])
        self.assertIsNotNone(self.opened[0][1])
        self.assertTrue(seen["res"], seen)
        self.assertEqual(len(self.dume_calls), 1, self.dume_calls)
        c = self.dume_calls[0]
        self.assertEqual((c["op"], c["target"], c["payload"]["stage"], c["requester"]), ("ledger.correct", "10", 2, build_progress_tick.REQUESTER))
        self.assertEqual(self.bucket.row("10")["stage"], 2)

    def test_dry_run_opens_with_no_sender_and_loads_no_client(self):
        rc, _seen, _ = self.main_kv(False)
        self.assertEqual((rc, self.opened, self.loaded, self.dume_calls), (0, [("pickup-path", None)], [], []))

    def test_a_client_that_cannot_be_loaded_is_not_checked_and_nothing_is_opened(self):
        def no_client():
            raise kv_ledger.NotChecked("NOT CHECKED: the tower dume_cli.py is not in /x: Dum-E cannot be reached")
        rc, _seen, _ = self.main_kv(True, load=no_client)
        self.assertEqual((rc, self.opened, self.bucket.row("10")["stage"]), (2, [], 1))

    def test_a_queue_that_does_not_answer_done_is_not_checked_and_the_stage_stays(self):
        self.reply = {"status": "queued"}
        _rc, seen, _ = self.main_kv(True)
        self.assertIsInstance(seen.get("exc"), kv_ledger.NotChecked)
        self.assertEqual(self.bucket.row("10")["stage"], 1)


if __name__ == "__main__":
    unittest.main()
