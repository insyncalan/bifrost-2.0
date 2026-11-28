"""P2-05: a hand merge of a ticket in state 4 (Ready to Merge) is flagged outside_pipeline, end to end. Design: a hand merge from states 1,2,3,4 is flagged;
rules T26 (state 4, the engine's MERGED) and T27 (1,2,3, effect outside_pipeline) differ, so the flag for state 4 must come from the input (collector actor
-> github_lines envelope -> gateway -> ledger row). Real path: a merged pull_request payload -> Collector -> github_lines.envelope -> dume.Gateway(engine_gate.decide)."""
import copy
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
FIX = HERE / "fixtures" / "p9a_stream"
T0 = 1_795_800_000


def merged_line(actor):
    from bifrost.collector import Collector
    item = json.loads((FIX / "10_pull_request.json").read_text())
    item["payload"]["pull_request"]["merged_by"]["login"] = actor
    item["payload"]["sender"]["login"] = actor
    out = []
    Collector(out.append).ingest(copy.deepcopy(item))
    return [e for e in out if e["name"] == "MERGED"][0]


class HandMergeFromState4(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, engine_gate
        d = tempfile.TemporaryDirectory(prefix="p205-")
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "ledger.db")
        self.gw = dume.Gateway(self.path, now=lambda: T0 + 100, decide=engine_gate.decide)
        self.addCleanup(self.gw.close)
        for i, (kind, extra) in enumerate((("TICKET_CREATED", {"issue": 1712, "title": "Row 1712", "labels": [], "body": "b", "url": None}), ("READY_CHECK_PASSED", {}),
                                           ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {})), 1):
            got = self.gw.append({"ticket": "1712", "seq": i, "source": "engine", "source_id": "s-%d" % i, "event": dict(extra, kind=kind), "actor": "x", "role": "Engine", "ts": T0 + i})
            self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(self.q("SELECT stage FROM ticket_state WHERE ticket = '1712'"), [(4,)])

    def q(self, sql):
        con = sqlite3.connect(self.path)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def feed(self, actor):
        from bifrost import merged
        line = merged_line(actor)
        env = merged.envelope(line)
        self.assertIsNotNone(env, line)
        self.gw.take_in(env)
        self.gw.replay()
        return env

    def test_1_a_human_merge_from_state_4_is_flagged_in_the_event_row_and_moves_to_5(self):
        env = self.feed("some-human")
        self.assertTrue(env["outside_pipeline"])
        self.assertEqual(self.q("SELECT kind, outside_pipeline FROM event_log WHERE kind = 'MERGED'"), [("MERGED", 1)], self.q("SELECT reason FROM rejected"))
        self.assertEqual(self.q("SELECT stage FROM ticket_state WHERE ticket = '1712'"), [(5,)])

    def test_2_the_engines_own_merge_from_state_4_is_not_flagged(self):
        env = self.feed("mergify[bot]")
        self.assertFalse(env["outside_pipeline"])
        self.assertEqual(self.q("SELECT kind, outside_pipeline FROM event_log WHERE kind = 'MERGED'"), [("MERGED", 0)], self.q("SELECT reason FROM rejected"))
        self.assertEqual(self.q("SELECT stage FROM ticket_state WHERE ticket = '1712'"), [(5,)])


if __name__ == "__main__":
    unittest.main()
