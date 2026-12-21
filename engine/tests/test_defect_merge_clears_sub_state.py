"""Row 2411 (Bifrost Defect): the merged_to_5 move from stage 4 to 5 left sub_state ready_to_merge on the stage 5 row (rows 2393 and 2394), so the engine view rejected the row and every all-row tick was NOT CHECKED.
The plan drops sub_state (kv_ledger.plan_move) but the write sent it as None at the top of the request, which the live consumer never reads (dume_consumer correct passes only stage and payload.fields).
Ruling (Jarvis WO-M73870): the clear travels as payload.fields.sub_state = None (the key present). Repo side only here (the consumer and ledger_cmds change is the tower-patch of this row, its own tests).
The sender below behaves like the LIVE consumer: it applies the stage and payload.fields, it ignores payload.sub_state. Fake bucket and guard, no queue, no network."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger, stage_queue, merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
from test_kv_merge_event import SHA, col, krow  # noqa: E402


class LiveLike(FakeStageSender):
    """applies the request the way the live consumer does: stage and payload.fields only; payload.sub_state is not read; fields.sub_state None clears the field"""

    def __call__(self, op, row, payload, key, by, reason):
        self.requests.append({"op": op, "row": row, "payload": payload, "key": key, "by": by, "reason": reason})
        bucket, guard, log_path = self.ledger.b, self.ledger.guard, self.ledger.log_path
        got = self._run(bucket.get(str(row)))
        old, rev = json.loads(got.value.decode()), got.revision
        new = dict(old, stage=payload["stage"])
        for k, v in (payload["fields"] or {}).items():
            if v is None and k in ("sub_state", "stage_numbering"):
                new.pop(k, None)
            else:
                new[k] = v
        cmd = key[len("tick-"):].rsplit("-", 2)[0]
        return self._run(guard.write(bucket, str(row), new, by=by, cmd=cmd, mode="update", last=rev, old=old, reason=reason, log_path=log_path))


def ledger(rows):
    k = fk.kvl(rows)
    k.stage_sender = LiveLike()
    k.stage_sender.bind(k)
    return k


class Clear(unittest.TestCase):
    def test_the_merge_write_leaves_no_sub_state(self):      # AP1
        k = ledger({"1": krow()})
        rep = me.kv_merge_tick(k, [col()])
        r = k.bucket.row("1")
        self.assertEqual((rep["writes"], rep["not_checked"], r["stage"], "sub_state" in r), (1, [], 5, False), (rep, r))
        self.assertEqual(len(k.stage_sender.requests), 1)

    def test_a_clear_is_not_sent_as_none(self):      # AP2: the request names the clear in payload.fields as an explicit key
        k = ledger({"1": krow()})
        me.kv_merge_tick(k, [col()])
        p = k.stage_sender.requests[0]["payload"]
        self.assertIn("sub_state", p["fields"])
        self.assertIsNone(p["fields"]["sub_state"])
        self.assertEqual(len([x for x in p["fields"] if x == "sub_state"]), 1)

    def test_moves_that_keep_a_sub_state_are_unchanged(self):      # AP3
        for step, sub in (("3", "qa"), ("4", "ready_to_merge"), ("4R", "rework")):
            with self.subTest(step=step):
                k = ledger({"1": krow(stage=3, sub="qa") if step == "4R" else dict(krow(stage=2, sub=None), stage_numbering=2)})
                k.move("1", step, "t", "r", apply=True)
                p = k.stage_sender.requests[0]["payload"]
                self.assertEqual(p["sub_state"], sub)
                self.assertNotIn("sub_state", p["fields"] or {})
        k = ledger({"1": krow(stage=4, sub="ready_to_merge")})      # 4 to 4R: the sub_state changes, it is not cleared
        k.move("1", "4R", "t", "r", apply=True)
        p = k.stage_sender.requests[0]["payload"]
        self.assertEqual((p["sub_state"], "sub_state" in (p["fields"] or {})), ("rework", False))

    def test_a_move_that_drops_sub_state_through_move_also_names_the_clear(self):      # AP3b: kv_ledger.move to a step with no sub_state (e.g. 4 to 5)
        k = ledger({"1": krow(stage=4, sub="ready_to_merge")})
        k.move("1", "5", "t", "r", apply=True)
        p = k.stage_sender.requests[0]["payload"]
        self.assertIsNone(p["fields"]["sub_state"])
        self.assertNotIn("sub_state", k.bucket.row("1"))

    def test_a_move_out_of_stage_3_or_to_0_sends_no_clear_and_goes_through(self):      # AP6: Hawkeye's CHANGES on 796db224 (the tower patch refuses the clear below stage 5)
        for frm, to, step in ((3, 2, "2"), (3, 0, "0")):
            with self.subTest(to=to):
                k = ledger({"1": krow(stage=frm, sub="qa")})
                k.move("1", step, "t", "r", apply=True)
                p = k.stage_sender.requests[0]["payload"]
                self.assertNotIn("sub_state", p["fields"] or {})
                self.assertEqual(k.bucket.row("1")["stage"], to)

    def test_the_helper_clears_only_into_5_or_6(self):
        old = {"stage": 4, "sub_state": "x"}
        for st, want in ((5, {"sub_state": None}), (6, {"sub_state": None}), (2, None), (0, None), (1, None)):
            self.assertEqual(stage_queue.with_sub_state_clear(old, {"stage": st}, None), want)

    def test_a_stale_sub_state_is_cleared_by_the_merge_write(self):      # AP4: a row like 2393 (stage 5, pr 7, sub_state left behind) is repaired by the merge write sent again, and only then
        stale = krow(stage=5, sub="ready_to_merge", gh_state={"pr": 7, "pr_state": "merged"})
        k = ledger({"1": stale})
        rep = me.kv_merge_tick(k, [col()])
        r = k.bucket.row("1")
        self.assertEqual((rep["writes"], rep["not_checked"], r["stage"], "sub_state" in r), (1, [], 5, False), (rep, r))
        self.assertIsNone(k.stage_sender.requests[0]["payload"]["fields"]["sub_state"])
        rev = k.bucket.rev
        again = me.kv_merge_tick(k, [col()])
        self.assertEqual((again["writes"], k.bucket.rev), (0, rev))      # nothing writes a second time
        other = ledger({"1": krow(stage=5, sub="ready_to_merge", pr=99)})      # another PR's merge does not repair a row of a different pr
        me.kv_merge_tick(other, [col()])
        self.assertIn("sub_state", other.bucket.row("1"))
        clean = ledger({"1": krow(stage=5, sub=None)})
        self.assertEqual(me.kv_merge_tick(clean, [col()])["writes"], 0)      # a clean stage 5 row: no write

    def test_a_row_shaped_like_2393_passes_the_engine_view(self):      # AP5
        k = ledger({"1": krow()})
        me.kv_merge_tick(k, [col()])
        self.assertEqual(kv_ledger.row_engine_stage(k.bucket.row("1"), "1"), (5, False))      # 1 row read, 0 NOT CHECKED
        with self.assertRaises(kv_ledger.NotChecked):      # the shape of the live rows before the fix
            kv_ledger.row_engine_stage(krow(stage=5, sub="ready_to_merge"), "1")


if __name__ == "__main__":
    unittest.main()
