"""P2-07: a GitHub fact for a ticket that is not in the pipeline is recorded in the ledger with the OUTSIDE_PIPELINE flag (design: "Activity outside the
pipeline is always recorded, never refused"). Fed as a real collector line through bifrost.github_lines into dume.Gateway with the state engine
(engine_gate.decide), a temporary ledger. The ticket has no state in the ledger: the fact is written, the ticket's state is not made or moved, and the
same line twice is one row. test_4_a in test_p2_decide.py only pins the decider's flag; this pins the ledger row."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

NOW = 1_795_800_000
LINE = {"name": "MERGED", "ticket": "3001", "pr": 77, "merge_sha": "b" * 40, "head_sha": "a" * 40, "time": "2026-11-27T10:00:00+04:00",
        "source_id": "pr-77-merged", "actor": "some-human", "outside_pipeline": True, "repo": "owner/repo"}


def github_lines_envelope(line):
    from bifrost import github_lines
    return github_lines.envelope(line)


class OutsidePipelineRecorded(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, engine_gate, github_lines
        d = tempfile.TemporaryDirectory(prefix="p207-")
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "ledger.db")
        self.gw = dume.Gateway(self.path, now=lambda: NOW, decide=engine_gate.decide)
        self.addCleanup(self.gw.close)
        self.env = github_lines.envelope(dict(LINE))

    def feed(self, times=1):
        out = []
        for _ in range(times):
            out.append(self.gw.take_in(self.env))
            out.append(self.gw.replay())
        return out

    def q(self, sql):
        con = sqlite3.connect(self.path)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def test_1_the_line_is_a_github_fact_flagged_outside_pipeline(self):
        self.assertEqual((self.env["source"], self.env["outside_pipeline"], self.env["event"]["kind"]), ("github", True, "MERGED"))

    def test_2_the_fact_is_recorded_with_the_flag(self):
        got = self.feed()
        self.assertEqual(self.q("SELECT ticket, source, kind, outside_pipeline FROM event_log"), [("3001", "github", "MERGED", 1)], (got, self.q("SELECT reason FROM rejected")))

    def test_3_the_ticket_state_is_not_moved(self):
        self.feed()
        self.assertEqual(self.q("SELECT count(*) FROM ticket_state WHERE ticket = '3001'"), [(0,)])

    def test_4_the_same_line_twice_is_one_row(self):
        self.feed(2)
        self.assertEqual(self.q("SELECT count(*) FROM event_log WHERE ticket = '3001'"), [(1,)])
        self.assertEqual(self.q("SELECT count(*) FROM rejected"), [(0,)])

    def test_5_a_non_outside_fact_with_no_row_is_still_refused(self):
        from bifrost import github_lines
        env = github_lines.envelope(dict(LINE, outside_pipeline=False, source_id="pr-77-inside"))
        out = self.gw.take_in(env)
        self.gw.replay()
        self.assertEqual(self.q("SELECT count(*) FROM event_log"), [(0,)], out)
        self.assertEqual(self.q("SELECT count(*) FROM rejected"), [(1,)])

    def test_6_a_ticket_with_no_state_is_skipped_by_the_recompute_and_others_are_not_touched(self):
        created = {"ticket": "3002", "seq": 1, "source": "engine", "source_id": "3002-1", "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                   "actor": "dume-bot", "role": "Engine", "ts": NOW}
        self.gw.take_in(created)
        self.gw.replay()
        self.feed()
        self.assertEqual(self.q("SELECT count(*) FROM event_log WHERE ticket = '3001'"), [(1,)])
        self.assertEqual(self.q("SELECT ticket FROM ticket_state"), [("3002",)])
        self.assertEqual(self.gw.self_check(), [])                     # the recompute passes the stateless ticket by (no crash, no row, no difference)
        live, again = self.gw.rebuild()
        self.assertEqual(([r["ticket"] for r in live], [r["ticket"] for r in again]), (["3002"], ["3002"]))
        self.assertEqual(self.q("SELECT ticket FROM ticket_state"), [("3002",)])

    def test_7_a_ticket_with_a_state_still_moves_on_an_outside_pipeline_fact(self):
        for seq, kind in ((1, "TICKET_CREATED"), (2, "READY_CHECK_PASSED")):
            self.gw.take_in({"ticket": "3002", "seq": seq, "source": "engine", "source_id": f"3002-{seq}", "event": {"kind": kind}, "actor": "dume-bot", "role": "Engine", "ts": NOW})
            self.gw.replay()
        self.assertEqual(self.q("SELECT stage FROM ticket_state WHERE ticket = '3002'"), [(1,)])
        self.gw.take_in(github_lines_envelope(dict(LINE, ticket="3002", source_id="pr-78-merged", pr=78)))
        self.gw.replay()
        self.assertEqual(self.q("SELECT stage, seq FROM ticket_state WHERE ticket = '3002'"), [(5, 3)])           # T27: the hand merge moves it to 5
        self.assertEqual(self.q("SELECT count(*) FROM event_log WHERE ticket = '3002' AND outside_pipeline = 1"), [(1,)])
        self.assertEqual(self.q("SELECT count(*) FROM rejected"), [(0,)])
        # and the ticket with no state: the append answer holds no stage, and no row is made
        got = self.gw.append(dict(self.env, ticket="3003", seq=1))
        self.assertEqual((got["status"], got["stage"]), ("accepted", None))
        self.assertEqual(self.q("SELECT count(*) FROM ticket_state WHERE ticket = '3003'"), [(0,)])


if __name__ == "__main__":
    unittest.main()
