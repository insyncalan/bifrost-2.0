"""G11 row 1895: tools/merge_failed_tick.py. A replayed MERGE_FAILED event moves nothing after a no-builder move or after a kept other-head job closed; an event whose pr or head is not the row's is refused (plan and write time). Fake bucket under the real KVLedger and guard."""
import json
import unittest
from unittest import mock

from tests.test_g11_merge_failed_tick import HEAD, NOW, ev, kvl, mft, row4, tick

OTHER = "d" * 40


def back_to_stage_4(k, ticket="1", **changes):
    """The job closed and the row went back to stage 4 (the replay then meets a stage 4 row)."""
    r = dict(k.bucket.row(ticket), sub_state="ready_to_merge", **changes)
    k.bucket.d[ticket] = (json.dumps(r).encode(), k.bucket.d[ticket][1] + 1)


class NoBuilder(unittest.TestCase):
    def test_replay_after_a_no_builder_move_moves_nothing(self):
        k = kvl({"1": row4(builder=None)})
        tick(k, [ev()], "--apply")
        self.assertEqual(k.bucket.updates, [])
        self.assertNotIn("rework_job", k.bucket.row("1"))
        self.assertNotIn("merge_failed_seen", k.bucket.row("1"))
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual((k.bucket.updates, k.bucket.row("1")["sub_state"]), ([], "ready_to_merge"))
        self.assertTrue(lines[0].startswith("merge failed tick moves=0 "), lines[0])
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: the row has no owner or no builder field") for x in lines), lines)


class KeptJob(unittest.TestCase):
    def test_replay_after_a_kept_other_head_job_closed_moves_nothing(self):
        old = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW - 7200), "closed_at": None}
        k = kvl({"1": row4(rework_job=old)})
        tick(k, [ev()], "--apply")
        self.assertEqual((k.bucket.row("1")["rework_job"], k.bucket.updates), (old, ["1"]))
        back_to_stage_4(k, rework_job=dict(old, closed_at="z"))
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["sub_state"]), (0, ["1"], "ready_to_merge"))
        self.assertTrue(any(x.startswith("already handled: ticket 1: ") for x in lines), lines)


class Refuse(unittest.TestCase):
    def test_plan_refuses_an_event_with_another_pr(self):
        for e in (ev(pr=8), ev(pr=None)):
            res = mft.plan({"1": row4()}, [e], NOW)
            self.assertEqual(res["moves"], [])
            self.assertEqual(len(res["not_checked"]), 1)
            self.assertTrue(res["not_checked"][0].startswith("NOT CHECKED"), res["not_checked"])
        res = mft.plan({"1": row4(pr=None)}, [ev()], NOW)      # a row with no pr: also refused
        self.assertEqual((res["moves"], len(res["not_checked"])), ([], 1))

    def test_plan_refuses_an_event_with_another_head(self):
        for r in (row4(gh_state={"pr": 7, "head_sha": OTHER}), row4(gh_state=None), row4(gh_state={"pr": 7}),
                  row4(gh_state={"pr": 7, "head_sha": HEAD[:8]}), row4(gh_state={"pr": 7, "head_sha": "C" * 40}),
                  row4(gh_state={"pr": 9, "head_sha": HEAD})):
            res = mft.plan({"1": r}, [ev()], NOW)
            self.assertEqual(res["moves"], [], r)
            self.assertEqual(len(res["not_checked"]), 1, r)
            self.assertTrue(res["not_checked"][0].startswith("NOT CHECKED"), res["not_checked"])
        res = mft.plan({"1": row4(gh_state={"pr": "7", "head_sha": HEAD}, pr="7")}, [ev()], NOW)      # pr compared as text
        self.assertEqual(len(res["moves"]), 1)


class Apply(unittest.TestCase):
    def test_apply_refuses_another_pr_or_head_and_writes_nothing(self):
        real = mft.plan
        for change in ({"pr": 8}, {"head": OTHER}):
            k = kvl({"1": row4()})

            def bad(rows, events, now, change=change):
                res = real(rows, events, now)
                res["moves"] = [dict(m, **change) for m in res["moves"]]
                return res
            with mock.patch.object(mft, "plan", bad):
                out = mft.run(k, [ev()], True, NOW)
            self.assertEqual((out["applied"], k.guard.calls, k.bucket.updates), ([], [], []), change)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in out["not_checked"]), out)
        k = kvl({"1": row4()})
        with mock.patch.object(mft, "plan", bad):
            rc, _ = tick(k, [ev()], "--apply")
        self.assertEqual((rc, k.guard.calls), (2, []))


class Keep(unittest.TestCase):
    def test_a_right_event_still_moves_and_a_closed_same_head_does_not(self):
        res = mft.plan({"1": row4()}, [ev()], NOW)
        self.assertEqual(len(res["moves"]), 1)
        done = {"head": HEAD, "lead": "dev-a", "opened_at": mft._iso(NOW - 7200), "closed_at": "y"}
        res = mft.plan({"1": row4(rework_job=done)}, [ev()], NOW)
        self.assertEqual((res["moves"], res["not_checked"]), ([], []))


if __name__ == "__main__":
    unittest.main()
