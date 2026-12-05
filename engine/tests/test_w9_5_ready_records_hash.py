"""The Ready check records the Five items hash on READY_CHECK_PASSED (design-v2.0 l.42): the event carries body_hash, feed.last_body_hash reads it, a later body change replaces it."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from bifrost import db, feed, ledger, ready, seed_stage

GOOD = (Path(__file__).resolve().parent / "fixtures" / "ready" / "pass_five_ui.md").read_text()


def env(sid, event, ts):
    return {"ticket": "7", "source": "t", "source_id": sid, "event": event, "actor": "a", "role": "Builder", "ts": ts}


class ReadyRecordsHash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.con = db.migrate(db.connect(os.path.join(self.tmp.name, "l.sqlite")))

    def test_the_ready_event_carries_the_hash_of_the_five_items(self):
        ev = ready.ready_passed_event(GOOD)
        self.assertEqual(ev["type"], "READY_CHECK_PASSED")
        self.assertEqual(ev["body_hash"], ready.five_items_hash(GOOD))
        self.assertTrue(ev["body_hash"])

    def test_last_body_hash_after_ready_check_is_the_recorded_hash(self):
        ledger.submit(self.con, env("c", {"type": "TICKET_CREATED", "body_hash": "a" * 64}, 1), 1, writer="Builder")
        o = ledger.submit(self.con, env("r", ready.ready_passed_event(GOOD), 2), 2, writer="Builder")
        self.assertEqual(o["status"], "accepted")
        self.assertEqual(feed.last_body_hash(self.con, "7"), ready.five_items_hash(GOOD))

    def test_a_body_change_after_the_ready_check_changes_the_last_hash(self):
        ledger.submit(self.con, env("c", {"type": "TICKET_CREATED", "body_hash": "a" * 64}, 1), 1, writer="Builder")
        ledger.submit(self.con, env("r", ready.ready_passed_event(GOOD), 2), 2, writer="Builder")
        ledger.submit(self.con, env("b", {"type": "BODY_CHANGED", "body_hash": "b" * 64}, 3), 3, writer="Builder")
        self.assertEqual(feed.last_body_hash(self.con, "7"), "b" * 64)

    def test_seed_stage_sends_the_ready_event_with_the_hash_when_it_has_the_body(self):
        e = seed_stage._envelope("7", "READY_CHECK_PASSED", 1, "1 Not started", 5, GOOD)
        self.assertEqual(e["event"]["body_hash"], ready.five_items_hash(GOOD))
        self.assertNotIn("body_hash", seed_stage._envelope("7", "READY_CHECK_PASSED", 1, "1 Not started", 5)["event"])
        self.assertNotIn("body_hash", seed_stage._envelope("7", "BUILD_ENTRY_CHECKED", 2, "3 PR open", 5, GOOD)["event"])


if __name__ == "__main__":
    unittest.main()
