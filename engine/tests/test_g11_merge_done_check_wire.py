"""Row 2062 (G11): kv_merge_tick runs the done-check gate through a seam; the failed event is engine-written by the gate file."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import feed, merge_event as me  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
SHA = "a" * 40
HEAD = "c" * 40
TIME = "2026-12-01T10:00:00+00:00"


def col(ticket="1", pr=7, sha=SHA):
    return {"event_id": "m%d" % pr, "source": "github", "source_id": "pr:%d:merged:%s" % (pr, sha), "name": "MERGED", "ticket": ticket, "pr": pr, "evidence": sha, "actor": "mergify[bot]", "time": TIME, "head_sha": HEAD, "result": "pass", "outside_pipeline": False}


class Wire(unittest.TestCase):
    def test_the_merge_tick_writes_no_merge_event_for_a_failing_check(self):
        sent = []
        rep = me.kv_merge_tick(None, [col()], write=lambda env: sent.append(env) or {"applied": True}, verdict_of=lambda env: ("Part of only", SHA))
        kinds = [e["event"]["type"] for e in sent]
        self.assertEqual((kinds.count("MERGED"), kinds.count("MERGE_DONE_CHECK_FAILED")), (0, 1))
        self.assertEqual(rep["not_checked"], [])

    def test_the_failed_event_is_engine_written_by_the_gate_file(self):
        self.assertEqual(feed.WRITER.get("MERGE_DONE_CHECK_FAILED"), "engine")
        path = feed.ENGINE_WRITERS.get("MERGE_DONE_CHECK_FAILED")
        self.assertEqual(path, "engine/bifrost/merge_done_check.py")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, path)))


if __name__ == "__main__":
    unittest.main()
