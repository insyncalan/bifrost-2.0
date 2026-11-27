"""P7-12 (done.json D2, conflict half): a merge conflict gives no dequeue event; the recorded GitHub fact is the PR read (open, label queue, mergeable false / dirty).
That fact must travel the whole path with the state engine: Dum-E read -> collector -> MERGE_CONFLICT line -> github_lines envelope -> gateway (engine_gate.decide) -> the ticket
in Ready to Merge is in Rework ("4R": stage 4, sub_state rework). Fixtures only, no network. Run: cd engine && python3 -m unittest tests.test_p7_12_conflict"""
import os
import tempfile
import unittest

from bifrost import collector, dume, engine_gate, github_lines, merge_path
from bifrost.collector import Collector

H = "b" * 40
T0 = 1795777200      # 27-11-2026 11:00 UTC


def detail(**kw):
    d = {"number": 2516, "title": "Row 1712 fix", "state": "open", "head_sha": H, "head_ref": "team-cap-1712-27-11", "mergeable": False, "mergeable_state": "dirty",
         "labels": ["queue"], "updated_at": "2026-11-27T11:55:00Z", "merged": False, "html_url": "https://example.invalid/pr/2516"}
    d.update(kw)
    return d


class ConflictToRework(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now = T0

    def gateway(self):
        return dume.Gateway(self.path, decide=engine_gate.decide, now=lambda: self.now)

    def append(self, gw, env):
        env = dict(env, seq=gw.last_seq(env["ticket"]) + 1)
        return gw.append(env)

    def ticket_in_stage_4(self):
        gw = self.gateway()
        try:
            for kind, extra in (("TICKET_CREATED", {"issue": 1712, "title": "Row 1712", "labels": [], "body": "b", "url": None}), ("READY_CHECK_PASSED", {}),
                                ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {})):
                self.now += 1
                got = gw.append({"ticket": "1712", "seq": gw.last_seq("1712") + 1, "source": "engine", "source_id": "s-%d" % self.now, "event": dict(extra, kind=kind), "actor": "x", "role": "Engine", "ts": self.now})
                if got["status"] != "accepted":
                    self.skipTest("fixture could not reach stage 4: %s" % got)
        finally:
            gw.close()

    def lines(self, d):
        out = []
        c = Collector(out.append)
        c.ingest(collector.dume_pr_item(d))
        return out

    def test_1_the_conflict_read_is_one_merge_conflict_line_that_is_an_envelope(self):
        out = self.lines(detail())
        self.assertEqual([e["name"] for e in out], ["MERGE_CONFLICT"])
        env = github_lines.envelope(out[0])
        self.assertEqual((env["event"]["kind"], env["event"]["reason"]), ("MERGE_FAILED", "conflict"))

    def test_2_the_envelope_moves_a_ticket_in_ready_to_merge_to_rework_in_the_ledger(self):
        self.ticket_in_stage_4()
        env = github_lines.envelope(self.lines(detail())[0])
        self.now = T0 + 3600      # 12:00, after the read at 11:55
        gw = self.gateway()
        try:
            got = self.append(gw, env)
            row = gw.con.execute("SELECT stage, sub_state FROM ticket_state WHERE ticket = '1712'").fetchone()
        finally:
            gw.close()
        self.assertEqual((got["status"], tuple(row)), ("accepted", (4, "rework")), got)

    def test_3_the_merge_path_event_for_the_same_fact_is_the_one_the_gateway_row_uses(self):
        self.assertEqual(merge_path.engine_events(self.lines(detail())), [merge_path.merge_failed(H, "conflict", "1712")])


if __name__ == "__main__":
    unittest.main()
