"""P7-14: the epic gate (owner rulings 28-11 00:16). A sub-ticket never enters QA, is queued or requests merge alone; an epic goes as a whole: only when every part is complete (ledger stage 4, 5 or 6, epic_gate.COMPLETE_STAGES).
A merge that already happened (MERGED event) is a fact: recorded, never refused, and epic_violations makes a 'violation:' line of it.
Epic input = the EPIC_SPLIT events of the ledger (epic_gate.epics_from_ledger) in the shape [{"epic": row, "parts": [{"row": row}]}]. Fed through dume.Gateway with engine_gate.decide_for(epics), a temporary ledger.
Run: cd engine && python3 -m unittest tests.test_p7_epic_gate"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

NOW = 1_795_800_000
H = "a" * 40
EPICS = [{"epic": "100", "parts": [{"row": "101"}, {"row": "102"}]}]


class Epic(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="p714-")
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "ledger.db")
        self.n = 0

    def seed(self, rows):
        """rows: [(ticket, stage, title)] seeded with the plain gateway (as bifrost.seed does)."""
        from bifrost import dume
        gw = dume.Gateway(self.path, now=lambda: NOW, backup=False)
        for t, stage, title in rows:
            got = gw.append({"ticket": t, "seq": 1, "source": "oldledger", "source_id": "seed-" + t, "actor": "old-ledger-seed", "role": "Engine", "ts": NOW - 100,
                             "stage": stage, "head": H, "event": {"kind": "SEEDED_FROM_OLD_LEDGER", "title": title, "owner": "o", "release": None}})
            self.assertEqual(got["status"], "accepted", got)
        gw.close()

    def gate(self, epics=EPICS):
        from bifrost import dume, engine_gate
        gw = dume.Gateway(self.path, now=lambda: NOW, decide=engine_gate.decide_for(epics), backup=False)
        self.addCleanup(gw.close)
        return gw

    def send(self, gw, t, kind, sid=None, **body):
        self.n += 1
        return gw.append({"ticket": t, "seq": gw.last_seq(t) + 1, "source": "t", "source_id": sid or "e%d" % self.n, "actor": "x", "role": "Engine", "ts": NOW,
                          "event": dict(kind=kind, **body)})

    def qa(self, gw, t, **kw):
        return self.send(gw, t, "BUILD_EXIT_CHECKED", result="pass", **kw)

    def rejected(self):
        con = sqlite3.connect(self.path)
        try:
            return [r[0] for r in con.execute("SELECT reason FROM rejected ORDER BY id")]
        finally:
            con.close()

    def test_1_sub_ticket_qa_entry_refused(self):
        self.seed([("100", 2, "Epic - x Features thing"), ("101", 2, "part 1"), ("102", 2, "part 2")])
        gw = self.gate()
        got = self.qa(gw, "101")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("sub-ticket of epic 100: the epic goes as a whole", got["reason"])
        self.assertEqual(gw.state("101")["stage"], 2)

    def test_2_sub_ticket_merge_refused(self):
        self.seed([("100", 2, "Epic - x"), ("101", 4, "part 1"), ("102", 5, "part 2")])
        gw = self.gate()
        got = self.send(gw, "101", "MERGE_QUEUED")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("sub-ticket of epic 100", got["reason"])
        self.assertEqual(gw.state("101")["stage"], 4)
        got = self.send(gw, "101", "MERGED")                              # already happened: a fact, recorded, never refused (ruling 3)
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(gw.state("101")["stage"], 5)

    def test_3_incomplete_epic_refused_qa_entry_and_merge_naming_open_children(self):
        self.seed([("100", 2, "Epic - x"), ("101", 5, "p1"), ("102", 2, "p2"), ("200", 4, "Epic - y")])
        gw = self.gate(EPICS + [{"epic": "200", "parts": [{"row": "102"}]}])
        got = self.qa(gw, "100")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("epic not complete: open sub-tickets: 102", got["reason"])
        self.assertNotIn("101", got["reason"].split("102")[0].split("open sub-tickets")[1])
        got = self.send(gw, "200", "MERGE_QUEUED")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("open sub-tickets: 102", got["reason"])
        got = self.send(gw, "200", "MERGED")                              # a fact: recorded, flagged by epic_violations
        self.assertEqual(got["status"], "accepted", got)

    def test_4_epic_with_all_children_complete_is_allowed_other_gates_still_apply(self):
        self.seed([("100", 2, "Epic - x"), ("101", 4, "p1"), ("102", 6, "p2")])
        gw = self.gate()
        got = self.qa(gw, "100")
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(gw.state("100")["stage"], 3)
        got = self.send(gw, "100", "NO_SUCH_ROW_EVENT")                 # a record, not a move: untouched
        self.assertEqual(got["status"], "accepted", got)

    def test_5_a_normal_ticket_is_unaffected(self):
        self.seed([("300", 2, "Fix the thing"), ("301", 4, "Epicenter fix")])
        gw = self.gate()
        self.assertEqual(self.qa(gw, "300")["status"], "accepted")
        self.assertEqual(self.send(gw, "301", "MERGED")["status"], "accepted")

    def test_6_hostile_no_parts_missing_row(self):
        self.seed([("100", 2, "Epic - x"), ("400", 2, "Epic - no parts"), ("500", 2, "plain"), ("101", 5, "p1")])
        gw = self.gate([{"epic": "100", "parts": [{"row": "101"}, {"row": "999"}]}, {"epic": "500", "parts": []}])
        got = self.qa(gw, "400")                                          # titled epic, in no list
        self.assertEqual((got["status"], got["reason"].split(": refused")[0].split("': ")[-1]), ("rejected", "epic has no sub-tickets, not complete"))
        got = self.qa(gw, "500")                                          # listed epic with an empty parts list
        self.assertIn("epic has no sub-tickets, not complete", got["reason"])
        got = self.qa(gw, "100")                                          # part 999 is not in the ledger
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("not in the ledger: 999", got["reason"])

    def test_7_title_forms_lowercase_and_no_blanks_count_as_epics_fail_closed(self):
        self.seed([("401", 2, "epic - x"), ("402", 2, "Epic-x"), ("403", 2, "Epic x")])
        gw = self.gate([])
        for t in ("401", "402"):
            self.assertIn("epic has no sub-tickets", self.qa(gw, t)["reason"])
        self.assertEqual(self.qa(gw, "403")["status"], "accepted")      # no dash: not marked as an epic

    def test_8_refusal_logged_once_per_event_through_the_inbox_and_replay(self):
        """The same rule as every other refusal: a queued event is refused once (the inbox item is marked rejected, a second replay logs nothing); a direct append of a refused event is one row per attempt."""
        self.seed([("100", 2, "Epic - x"), ("101", 2, "p1"), ("102", 2, "p2")])
        gw = self.gate()
        env = {"ticket": "101", "source": "t", "source_id": "same", "actor": "x", "role": "Engine", "ts": NOW, "event": {"kind": "BUILD_EXIT_CHECKED", "result": "pass"}}
        self.assertEqual(gw.take_in(env), "queued")
        self.assertEqual(gw.replay()["rejected"], 1)
        self.assertEqual(len(self.rejected()), 1)
        self.assertEqual(gw.take_in(env), "duplicate")
        self.assertEqual(gw.replay()["rejected"], 0)
        self.assertEqual(len(self.rejected()), 1)
        self.assertIn("sub-ticket of epic 100", self.rejected()[0])
        con = sqlite3.connect(self.path)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE ticket = '101'").fetchone()[0], 1)      # only the seed
        con.close()

    def test_9_the_gate_is_off_without_epics_wiring(self):
        from bifrost import dume, engine_gate
        self.seed([("101", 2, "part")])
        gw = dume.Gateway(self.path, now=lambda: NOW, decide=engine_gate.decide, backup=False)
        self.addCleanup(gw.close)
        self.assertEqual(self.qa(gw, "101")["status"], "accepted")

    def test_10_all_parts_at_stage_4_enter_qa_and_mixed_4_5_6_too(self):
        self.seed([("100", 2, "Epic - x"), ("101", 4, "p1"), ("102", 4, "p2"), ("200", 2, "Epic - y"), ("201", 4, "q1"), ("202", 5, "q2"), ("300", 2, "Epic - z"), ("301", 6, "r1"), ("302", 4, "r2")])
        gw = self.gate(EPICS + [{"epic": "200", "parts": [{"row": "201"}, {"row": "202"}]}, {"epic": "300", "parts": [{"row": "301"}, {"row": "302"}]}])
        for e in ("100", "200", "300"):
            self.assertEqual(self.qa(gw, e)["status"], "accepted", e)

    def test_11_one_part_at_stage_3_refuses_the_epic_naming_it_only(self):
        self.seed([("100", 2, "Epic - x"), ("101", 4, "p1"), ("102", 3, "p2")])
        got = self.qa(self.gate(), "100")
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("open sub-tickets: 102:", got["reason"])
        self.assertNotIn("101", got["reason"])

    def test_12_a_part_alone_is_refused_at_qa_entry_queue_and_merge_request(self):
        """MERGE_QUEUED (T19) is the queue and merge-request step: the transition list has no other event for it."""
        self.seed([("100", 2, "Epic - x"), ("101", 2, "p1"), ("102", 4, "p2")])
        gw = self.gate()
        for t, kind in (("101", "BUILD_EXIT_CHECKED"), ("102", "MERGE_QUEUED")):
            got = self.qa(gw, t) if kind == "BUILD_EXIT_CHECKED" else self.send(gw, t, kind)
            self.assertEqual(got["status"], "rejected", (t, got))
            self.assertIn("sub-ticket of epic 100", got["reason"])
        self.assertEqual((gw.state("101")["stage"], gw.state("102")["stage"]), (2, 4))

    def test_13_a_part_at_stage_4_is_not_refused_for_moves_inside_build_and_read(self):
        self.seed([("100", 2, "Epic - x"), ("101", 3, "p1"), ("102", 4, "p2")])
        gw = self.gate()
        self.assertEqual(self.send(gw, "101", "QA_PASSED")["status"], "accepted")          # 3 -> 4: the read approval
        self.assertEqual(gw.state("101")["stage"], 4)
        self.assertEqual(self.send(gw, "102", "MERGE_FAILED")["status"], "accepted")       # 4 -> 4R
        self.assertEqual(self.send(gw, "102", "REWORK_SUBMITTED", result="pass")["status"], "accepted")
        self.assertEqual(self.send(gw, "102", "HEAD_CHANGED")["status"], "accepted")
        self.assertEqual(gw.state("102")["stage"], 4)

    def test_14_epic_violations_merged_part_is_recorded_and_flagged(self):
        from bifrost import epic_gate
        self.seed([("100", 2, "Epic - x"), ("101", 4, "p1"), ("102", 4, "p2")])
        gw = self.gate()
        self.assertEqual(self.send(gw, "101", "MERGED")["status"], "accepted")
        self.assertEqual(gw.state("101")["stage"], 5)
        self.assertEqual(epic_gate.epic_violations(self.path, EPICS), ["violation: part 101 of epic 100 merged alone"])

    def test_15_epic_merged_whole_no_violation_and_with_part_below_4_violation(self):
        from bifrost import epic_gate
        self.seed([("100", 2, "Epic - x"), ("101", 4, "p1"), ("102", 5, "p2"), ("200", 4, "Epic - y"), ("201", 4, "q1"), ("202", 3, "q2")])
        gw = self.gate()
        self.assertEqual(self.send(gw, "100", "MERGED")["status"], "accepted")
        self.assertEqual(self.send(gw, "101", "MERGED")["status"], "accepted")      # the epic's own transition carries its parts: after the epic's MERGED it is no violation
        self.assertEqual(epic_gate.epic_violations(self.path, EPICS), [])
        e2 = [{"epic": "200", "parts": [{"row": "201"}, {"row": "202"}]}]
        self.assertEqual(self.send(gw, "200", "MERGED")["status"], "accepted")
        self.assertEqual(epic_gate.epic_violations(self.path, EPICS + e2), ["violation: epic 200 merged with part 202 below stage 4"])

    def test_16_epics_from_ledger_reads_the_last_epic_split_event_with_parts(self):
        from bifrost import epic_gate
        self.seed([("100", 2, "Epic - 2 Features x")])
        gw = self.gate([])
        self.send(gw, "100", "EPIC_SPLIT", epic="100", title="Epic - 1 Features x", parts=["101"])
        self.send(gw, "100", "EPIC_SPLIT", epic="100", title="Epic - 2 Features x", parts=["101", "102"])
        self.assertEqual(epic_gate.epics_from_ledger(self.path), [{"epic": "100", "title": "Epic - 2 Features x", "parts": [{"row": "101", "merged": False}, {"row": "102", "merged": False}]}])
        self.assertEqual(epic_gate.epics_from_ledger(self.path, ["102"])[0]["parts"][1]["merged"], True)

    def test_17_the_ledger_selfcheck_prints_the_violation_lines(self):
        from bifrost import ledger_check
        self.seed([("100", 2, "Epic - x"), ("101", 4, "p1"), ("102", 4, "p2")])
        gw = self.gate()
        self.send(gw, "101", "MERGED")
        gw.close()
        got = ledger_check.selfcheck(self.path, epics=EPICS)
        self.assertIn("violation: part 101 of epic 100 merged alone", got["lines"])
        self.assertEqual(got["code"], 1)


if __name__ == "__main__":
    unittest.main()
