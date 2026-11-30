"""P5 (row 1826): the Collector sets hand_tag on RELEASE_PUBLISHED, so rule rows T37 (hand_tag true, outside_pipeline) and T41 (hand_tag false, pipeline publish) can match.
Real Collector, real feed.envelope, real ledger on a ticket at stage 5."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import feed, ledger  # noqa: E402
from bifrost.collector import Collector, PIPELINE_ACTORS  # noqa: E402
from test_p5_release_wire import Ledger  # noqa: E402


def release(who, draft=False):
    return {"event": "release", "delivery": "d-" + who, "payload": {"action": "published", "sender": {"login": who}, "repository": {"full_name": "o/r"},
            "release": {"id": 7, "tag_name": "v2.0.9", "draft": draft, "published_at": "2026-11-30T10:00:00Z", "target_commitish": "main"}}}


def submit(led, who):
    evs = Collector().ingest(release(who))
    assert len(evs) == 1, evs
    env = feed.envelope(dict(evs[0], ticket="1"))
    return env, ledger.submit(led.con, env, 1)


def last_row(led):
    return led.con.execute("SELECT kind, outside_pipeline, body FROM event_log WHERE ticket = '1' ORDER BY seq DESC LIMIT 1").fetchone()


class HandTag(unittest.TestCase):
    def test_1_a_pipeline_actor_release_is_accepted_by_t41_stays_5_not_outside(self):
        led = Ledger()
        env, out = submit(led, PIPELINE_ACTORS[1])
        self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(led.stage("1"), 5)
        k, outside, _ = last_row(led)
        self.assertEqual((k, outside), ("RELEASE_PUBLISHED", 0))

    def test_2_a_human_release_matches_t37_stays_5_flagged_outside(self):
        led = Ledger()
        env, out = submit(led, "some-human")
        self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(led.stage("1"), 5)
        k, outside, _ = last_row(led)
        self.assertEqual((k, outside), ("RELEASE_PUBLISHED", 1))

    def test_3_the_event_body_carries_hand_tag_as_a_real_bool(self):
        for who, want in ((PIPELINE_ACTORS[0], False), (PIPELINE_ACTORS[1], False), ("some-human", True)):
            env, _ = submit(Ledger(), who)
            self.assertIs(env["event"]["hand_tag"], want, who)
            self.assertIs(json.loads(json.dumps(env["event"]))["hand_tag"], want)

    def test_4_a_draft_release_gives_no_event(self):
        self.assertEqual(Collector().ingest(release("some-human", draft=True)), [])


if __name__ == "__main__":
    unittest.main()
