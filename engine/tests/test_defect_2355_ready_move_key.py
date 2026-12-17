"""Row 2355: the board move of tools/ready_fix_tick.py carries a key that changes per move: dume_key("ready-move", ticket, <KV revision read after the stage 1 write>), or the sweep's start second when there is no KV handle.
Before, the key was sha1(ticket) only: the queue dropped a second move of the same ticket as a duplicate and answered the OLD result, and the tick counted it. An answer whose integer ts is older than the send minus 5 s is NOT CHECKED (exit 2 with a KV handle).
A fixture of the documented result form (dume_queue.py:5: {key, status, op, ..., ts, ms}); no real Dum-E result was read. Fakes only."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from argparse import Namespace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import test_defect_2340_ready_fix_kv_stage as g  # noqa: E402
import test_g11_v1_ready_fix_move as v1  # noqa: E402
import ready_fix_tick as tick  # noqa: E402

FIELD = 4242


def args(tmp):
    Path(tmp, "items.json").write_text(json.dumps([{"id": "PVTI_abc123", "type": "Issue", "content": {"repository": v1.shadow_daily.PLAN_REPO, "number": 7}, "status": "0 Backlog"}]))
    Path(tmp, "opts.json").write_text(json.dumps({"status": {v1.READY: "OPT_READY"}}))
    return Namespace(board_json=os.path.join(tmp, "items.json"), options=os.path.join(tmp, "opts.json"), status_field=FIELD, requester="req-test", wait=5)


class Kv:
    """a KV handle with a scripted revision: move() sets stage 1 and keeps the revision it was given"""
    def __init__(self, rev):
        self.rev, self.stage = rev, 0

    def get(self, t):
        return ({"stage": self.stage, "stage_numbering": 2, "ready_hash": "h", "owner": "owner-a"}, self.rev)      # row 2369: the fake row has an owner (the move now needs one, from the row or the card Team)

    def move(self, t, step, cmd, reason, apply=False, if_rev=None, **kw):
        self.stage = int(step)
        return {"applied": True}


class Recorder:
    def __init__(self, reply=None):
        self.keys, self.reply = [], reply or {"status": "done"}

    def __call__(self, op, repo, target, payload, requester, key, reason="", wait=90):
        self.keys.append(key)
        return dict(self.reply)


class Keys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.a = args(self.tmp)
        p = mock.patch.object(tick.time, "time", lambda: 1000)
        p.start()
        self.addCleanup(p.stop)

    def test_two_moves_with_different_revisions_send_different_keys(self):      # AP1
        d, kv = Recorder(), Kv(5)
        mv = tick.make_move(d, self.a, kvl=kv)
        mv("7")
        kv.rev, kv.stage = 9, 0      # the card was put back, the row moved again: a new revision
        mv("7")
        self.assertEqual(len(d.keys), 2, d.keys)
        self.assertEqual(len(set(d.keys)), 2, d.keys)

    def test_the_same_revision_sends_the_same_key(self):      # AP2 (pin)
        d, kv = Recorder(), Kv(5)
        mv = tick.make_move(d, self.a, kvl=kv)
        mv("7")
        kv.stage = 0      # a retry of the same move: the revision read is the same
        mv("7")
        self.assertEqual((len(d.keys), len(set(d.keys))), (2, 1), d.keys)

    def test_an_unreadable_revision_sends_nothing(self):
        d, kv, failed = Recorder(), Kv(5), []
        real = kv.get
        kv.get = lambda t: real(t) if kv.stage == 0 else None      # the read after the stage 1 write finds nothing
        with self.assertRaises(tick.NotWired):
            tick.make_move(d, self.a, kvl=kv, kv_failed=failed)("7")
        self.assertEqual((d.keys, failed), ([], ["7"]))

    def test_without_kv_a_later_sweep_sends_a_new_key(self):      # AP5
        keys = []
        for sec in (1000, 1000, 1001):
            d = Recorder()
            with mock.patch.object(tick.time, "time", lambda s=sec: s):
                mv = tick.make_move(d, self.a)
            mv("7")
            if sec == 1000 and not keys:
                mv("7")      # a retry inside the same sweep keeps its key
                self.assertEqual(len(set(d.keys)), 1, d.keys)
            keys.append(d.keys[0])
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], keys[2])


class Replay(unittest.TestCase):
    def test_a_replayed_old_answer_is_not_checked_exit_2(self):      # AP3
        r = g.kv_rig()
        r.dume.reply_ts = 900      # the send is at 1000 (the rig clock): 100 s old
        rc, out = g.apply(r)
        self.assertEqual(rc, 2, out)
        self.assertFalse(any(x.startswith("move 7") for x in out), out)
        self.assertTrue(any("not_checked: 7" in x and "replayed" in x for x in out), out)
        self.assertEqual(g.kv_row(r)["stage"], 1)      # no rollback

    def test_fresh_and_timestampless_answers_are_still_counted(self):      # AP4 (pin)
        for ts, mode in ((None, "done"), (1000, "done"), (996, "done"), (1003, "done")):
            r = g.kv_rig()
            r.dume.reply_ts = ts
            rc, out = g.apply(r)
            self.assertEqual((rc, len(r.dume.moves())), (0, 1), (ts, out))
            self.assertIn("move 7: move to Ready", out)


def _patch():
    """MoveDume answers with a ts when the test sets reply_ts (the documented result form)"""
    orig = v1.MoveDume.__call__

    def call(self, op, repo, target, payload, requester, key, reason="", wait=90):
        res = orig(self, op, repo, target, payload, requester, key, reason, wait)
        ts = getattr(self, "reply_ts", None)
        if op == "project.field.set" and ts is not None and isinstance(res, dict):
            res = dict(res, ts=ts)
        return res
    v1.MoveDume.__call__ = call


_patch()

if __name__ == "__main__":
    unittest.main()
