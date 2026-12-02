"""Row 1893 AP2: the 500-event cap of tools/merge_tick_run.py never drops a MERGED event the KV has not taken (a refused one stays pending until the KV takes it)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import merge_tick_run  # noqa: E402


class Cap(unittest.TestCase):
    def test_a_refused_merged_event_survives_the_500_cap(self):
        merged = {"event_id": "m0", "name": "MERGED", "source": "github", "ticket": "7"}
        pending = [merged]
        for i in range(merge_tick_run.KEEP + 1):      # 501 events, the refused MERGED one is the oldest
            ev = {"event_id": "e%d" % i, "name": "X"}
            if i == 0:
                self.assertFalse(merge_tick_run.add_event(pending, merged))      # already there: a repeat is not new
            self.assertTrue(merge_tick_run.add_event(pending, ev))
        ids = [e["event_id"] for e in pending]
        self.assertIn("m0", ids)      # the refused MERGED event is kept apart from the cap
        others = [e for e in ids if e != "m0"]
        self.assertEqual((len(others), others[0], others[-1]), (merge_tick_run.KEEP, "e1", "e%d" % merge_tick_run.KEEP))      # the 500 newest of the rest
        self.assertEqual(len(pending), merge_tick_run.KEEP + 1)

    def test_events_that_are_not_merged_still_stop_at_500(self):
        pending = []
        for i in range(merge_tick_run.KEEP + 5):
            merge_tick_run.add_event(pending, {"event_id": "e%d" % i, "name": "CI_RESULT", "source": "github"})
        self.assertEqual((len(pending), pending[0]["event_id"]), (merge_tick_run.KEEP, "e5"))


if __name__ == "__main__":
    unittest.main()
