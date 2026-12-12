"""Row 2328 (AP1-AP3, AP5): tools/build_progress_tick.py opens its DEFAULT write handle with a Dum-E stage_sender, so `--kv --apply` can move a BUILD_STOPPED stage 2 row to stage 1
(kv_ledger refuses a stage change without a sender, row 2276). Fakes only: the tower dume client is a recording function, the KV is the in-memory bucket of kvfake_merge under the real
KVLedger and back_move.run_kv; no network, no queue. Built on Base and entry of test_g11_v2136_build_stopped_kv_move (an injected kv_open, used by every old test, is not touched)."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import build_progress_tick  # noqa: E402
import ready_fix_tick  # noqa: E402
import kvfake_merge as fk  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
from test_g11_v2136_build_stopped_kv_move import Base, entry  # noqa: E402

kv_ledger = fk.kv_ledger


class Rig(Base):
    def setUp(self):
        super().setUp()
        self.bucket = fk.Bucket({"10": {"stage": 2, "stage_numbering": 2}})
        self.dume_calls, self.reply = [], {"status": "done"}
        self.sender_seen, self.fake_queue = [], None

    def dume_send(self, op, repo, target, payload, requester, key, reason="", wait=90, retry_sleep=3):
        self.dume_calls.append({"op": op, "repo": repo, "target": target, "payload": payload, "requester": requester, "key": key, "reason": reason})
        if self.reply.get("status") in ("done", "noop"):
            self.fake_queue(op, target, payload, key, requester, reason)      # the queue applies the request to the fake KV
        return self.reply

    def open_live(self, by, wo_dir=None, stage_sender=None):
        self.sender_seen.append(stage_sender)
        kvl = kv_ledger.KVLedger(self.bucket, fk.ledger_guard, by=by, stage_sender=stage_sender)
        self.fake_queue = FakeStageSender()
        self.fake_queue.bind(kvl)
        self.addCleanup(kvl.loop.close)
        return kvl

    def apply(self, load=None, extra=("--apply",)):
        load = load or (lambda: self.dume_send)
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(ready_fix_tick, "load_dume", load):
            return self.run_main(entry(), extra=extra, kv=False)

    def files(self):
        out = []
        for root, _, names in os.walk(os.path.join(self.dir, "state")):
            out += [n for n in names]
        return out


class StageSender(Rig):
    def test_apply_sends_one_ledger_correct_to_stage_1(self):
        rc = self.apply()
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(len(self.dume_calls), 1, self.dume_calls)
        c = self.dume_calls[0]
        self.assertEqual((c["op"], c["repo"], c["target"], c["payload"]["stage"]), ("ledger.correct", "plan", "10", 1))
        self.assertEqual(self.bucket.row("10")["stage"], 1)      # the queue applied it to the fake KV
        self.assertEqual(len(self.ran), 1)      # the bundle ran once, before the move

    def test_dry_run_sends_nothing(self):
        called = []
        rc = self.apply(load=lambda: called.append(1) or self.dume_send, extra=())
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual((self.dume_calls, self.sender_seen, called), ([], [], []))
        self.assertTrue(any(x.startswith("would move: ticket 10 KV stage 2 -> 1") for x in self.lines), self.lines)

    def test_unreachable_queue_is_not_checked_nothing_written(self):
        def no_client():
            raise kv_ledger.NotChecked("NOT CHECKED: the tower dume_cli.py is not in /x: Dum-E cannot be reached")
        rc = self.apply(load=no_client)      # the sender cannot be built: nothing is opened, bundled or recorded
        self.assertEqual(rc, 2, self.lines)
        self.assertTrue(any("Dum-E cannot be reached" in x for x in self.lines), self.lines)
        self.assertEqual((self.ran, self.files(), self.bucket.row("10")["stage"], self.sender_seen), ([], [], 2, []))

    def test_a_queue_that_does_not_answer_done_is_not_checked_and_records_nothing(self):
        self.reply = {"status": "queued"}
        rc = self.apply()
        self.assertEqual(rc, 2, self.lines)
        self.assertTrue(any("NOT CHECKED" in x and "10" in x for x in self.lines), self.lines)
        self.assertEqual(self.bucket.row("10")["stage"], 2)
        self.assertFalse([f for f in self.files() if f.endswith(".done")], self.files())      # no once-record: a rerun retries

    def test_request_carries_the_key_and_if_rev_read(self):
        rev = self.bucket.d["10"][1]
        self.assertEqual(self.apply(), 0, self.lines)
        c = self.dume_calls[0]
        self.assertRegex(c["key"], r"\Atick-[A-Za-z0-9_.:-]+-10-%d\Z" % rev)
        self.assertEqual(c["payload"]["if_rev"], rev)
        self.assertEqual(c["requester"], build_progress_tick.REQUESTER)


if __name__ == "__main__":
    unittest.main()
