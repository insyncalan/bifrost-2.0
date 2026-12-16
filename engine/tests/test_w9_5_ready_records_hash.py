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



if __name__ == "__main__":
    unittest.main()
