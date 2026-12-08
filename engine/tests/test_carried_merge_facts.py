"""Row 2277: carried_envelope(ticket, carried, ts) turns the 5 facts of a PR merged by hand (pr, merged_at, merge_sha, head_sha, checks) into the merge envelope kv_plan and kv_writer already take, or names the facts that are missing. Stub KV bucket (kvfake_merge): no real KV, queue, network, gh, cron or say.sh."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402

SHA = "a" * 40
HEAD = "c" * 40
AT = "2026-12-08T03:52:01Z"
TS = 1796701921      # 2026-12-08T03:52:01Z
CHECKS = [["Tests passed", "success", "2026-12-08T03:50:00Z"]]


def carried(**k):
    d = {"pr": 7, "merged_at": AT, "merge_sha": SHA, "head_sha": HEAD, "checks": [list(c) for c in CHECKS]}
    d.update(k)
    return d


def row(stage=2, **k):
    return dict({"row": 1, "stage": stage, "pr": 7, "title": "t", "owner": "o", "stage_numbering": 2}, **k)


class Carried(unittest.TestCase):
    def test_carried_facts_build_a_merge_envelope(self):
        env, missing = me.carried_envelope("1", carried(), TS)
        self.assertEqual(missing, [])
        ev = env["event"]
        self.assertIs(ev["hand_merge"], True)
        self.assertEqual(me.env_identity(env), (7, AT, SHA))
        self.assertEqual(ev["gh_state_facts"], {"pr": 7, "merged_at": AT, "head_sha": HEAD, "merge_sha": SHA, "checks": CHECKS})
        self.assertEqual((ev["pr"], ev["sha"], env["ticket"], env["ts"]), (7, SHA, "1", TS))

    def test_no_marker_row_gets_stage_and_marker_from_carried_facts(self):
        k = fk.kvl({"1": row(2)})
        env, missing = me.carried_envelope("1", carried(), TS)
        self.assertEqual(missing, [])
        out = me.kv_writer(k)(env)
        r = k.bucket.row("1")
        self.assertEqual((out["applied"], k.bucket.updates), (True, ["1"]))      # ONE write
        self.assertEqual(r["stage"], 5)      # stage 2 -> 5
        self.assertEqual(r["merge_event"], {"pr": 7, "merged_at": AT, "sha": SHA})
        self.assertEqual((r["gh_state"]["pr_state"], r["gh_state"]["merge_sha"], r["gh_state"]["head_sha"]), ("merged", SHA, HEAD))

    def test_each_missing_carried_fact_is_named_with_zero_writes(self):
        k = fk.kvl({"1": row(2)})
        for name in ("pr", "merged_at", "head_sha", "merge_sha", "checks"):
            for bad in ("absent", None, "", [] if name == "checks" else 0):
                c = carried()
                if bad == "absent":
                    del c[name]
                else:
                    c[name] = bad
                env, missing = me.carried_envelope("1", c, TS)
                self.assertEqual((env, missing), (None, [name]), (name, bad))
        self.assertEqual((k.bucket.updates, k.bucket.row("1")), ([], row(2)))      # a caller that gets (None, [name]) has nothing to write
        for c in (carried(pr=True), carried(pr="7"), carried(head_sha="A" * 40), carried(merge_sha="a" * 39), carried(checks="x"), None, []):
            env, missing = me.carried_envelope("1", c, TS)
            self.assertIsNone(env)
            self.assertTrue(missing, c)
        self.assertEqual(me.carried_envelope("1", carried(), 0)[0], None)
        self.assertEqual(me.carried_envelope(" ", carried(), TS)[0], None)

    def test_carried_envelope_identity_equals_the_row_marker(self):
        env, _ = me.carried_envelope("1", carried(), TS)
        r = row(2, merge_event={"pr": 7, "merged_at": AT, "sha": SHA})
        self.assertEqual(me.env_identity(env), me.marker_of(r))
        self.assertEqual(me.kv_plan(r, env, me.back_move.load_rules()), (None, ["already recorded: no change"]))


if __name__ == "__main__":
    unittest.main()
