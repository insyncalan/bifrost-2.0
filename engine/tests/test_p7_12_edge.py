"""P7-12 edge pins (conflict -> Rework): cases test_p7_12_conflict and test_p7_d2_conflict do not pin. Fixtures only, temp ledger, no network.
Run: cd engine && python3 -m unittest tests.test_p7_12_edge"""
import os
import tempfile
import unittest

from bifrost import collector, dume, engine_gate, github_lines, merge_path
from bifrost.collector import Collector
from tests.test_p7_12_conflict import detail, H, T0

H2 = "c" * 40
PREP = (("TICKET_CREATED", {"issue": 0, "title": "Row", "labels": [], "body": "b", "url": None}), ("READY_CHECK_PASSED", {}),
        ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}))


def lines(*ds):
    out = []
    c = Collector(out.append)
    for d in ds:
        c.ingest(collector.dume_pr_item(d))
    return out


class Edge(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now = T0
        self.gw = dume.Gateway(self.path, decide=engine_gate.decide, now=lambda: self.now)
        self.addCleanup(self.gw.close)

    def put(self, ticket, kind, extra=None):
        self.now += 1
        return self.gw.append({"ticket": ticket, "seq": self.gw.last_seq(ticket) + 1, "source": "engine", "source_id": "s-%s-%d" % (ticket, self.now),
                               "event": dict(extra or {}, kind=kind), "actor": "x", "role": "Engine", "ts": self.now})

    def ticket(self, t, upto=5):
        for kind, extra in PREP[:upto]:
            got = self.put(t, kind, dict(extra, issue=int(t)) if kind == "TICKET_CREATED" else extra)
            self.assertEqual(got["status"], "accepted", got)

    def send(self, line):
        env = github_lines.envelope(line)
        self.now = max(self.now, T0 + 3600) + 1
        return self.gw.append(dict(env, seq=self.gw.last_seq(env["ticket"]) + 1))

    def state(self, t):
        r = self.gw.con.execute("SELECT stage, sub_state FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
        return tuple(r) if r else None

    def count(self, t):
        return self.gw.con.execute("SELECT count(*) FROM event_log WHERE ticket = ? AND kind = 'MERGE_FAILED'", (t,)).fetchone()[0]

    def test_1_a_conflict_on_a_ticket_not_in_ready_to_merge_moves_nothing(self):
        self.ticket("1712", upto=4)      # stage 3, QA not passed
        before = self.state("1712")
        got = self.send(lines(detail())[0])
        self.assertNotEqual(got["status"], "accepted", got)
        self.assertEqual(self.state("1712"), before)

    def test_2_a_conflict_for_a_ticket_with_no_ledger_row_creates_no_state(self):
        got = self.send(lines(detail())[0])
        self.assertNotEqual(got["status"], "accepted", got)
        self.assertIsNone(self.state("1712"))

    def test_3_the_same_conflict_sent_twice_is_one_event_and_stays_in_rework(self):
        self.ticket("1712")
        line = lines(detail())[0]
        first = self.send(line)
        second = self.send(line)
        self.assertEqual(first["status"], "accepted", first)
        self.assertNotEqual(second["status"], "accepted", second)
        self.assertEqual((self.state("1712"), self.count("1712")), ((4, "rework"), 1))

    def test_4_a_second_conflict_on_a_new_head_while_in_rework_stays_in_rework_and_does_not_raise(self):
        self.ticket("1712")
        a, b = lines(detail(), detail(head_sha=H2))
        self.assertNotEqual(a["source_id"], b["source_id"])
        self.assertEqual(self.send(a)["status"], "accepted")
        self.send(b)
        self.assertEqual(self.state("1712"), (4, "rework"))

    def test_5_a_conflict_on_another_ticket_does_not_move_this_one(self):
        self.ticket("1712")
        self.ticket("1713")
        got = self.send(lines(detail(number=2517, title="Row 1713 fix", head_ref="team-cap-1713-27-11"))[0])
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(self.state("1713"), (4, "rework"))
        self.assertNotEqual(self.state("1712"), (4, "rework"))

    def test_6_the_envelope_id_names_pr_and_head_so_a_new_head_is_a_new_event(self):
        a, b = lines(detail(), detail(head_sha=H2))
        self.assertEqual([e["head_sha"] for e in (a, b)], [H, H2])
        ea, eb = github_lines.envelope(a), github_lines.envelope(b)
        self.assertNotEqual(ea["source_id"], eb["source_id"])
        self.assertEqual((ea["head"], eb["head"]), (H, H2))

    def test_7_a_conflict_read_without_the_queue_label_gives_no_line(self):
        self.assertEqual(lines(detail(labels=[]), detail(labels=["other"], head_sha=H2)), [])

    def test_7b_the_same_conflict_read_three_times_is_one_line(self):
        self.assertEqual([e["name"] for e in lines(detail(), detail(), detail())], ["MERGE_CONFLICT"])

    def test_8_a_conflict_line_without_a_pr_number_or_a_full_head_is_no_envelope(self):
        line = lines(detail())[0]
        self.assertIsNone(github_lines.envelope(dict(line, pr=None)))
        self.assertIsNone(github_lines.envelope(dict(line, pr=0)))
        self.assertIsNone(github_lines.envelope(dict(line, head_sha=H[:7])))
        self.assertIsNone(github_lines.envelope(dict(line, head_sha=None)))
        self.assertIsNone(github_lines.envelope(dict(line, ticket=None)))
        self.assertIsNone(github_lines.envelope(dict(line, time="2026-11-27T11:55:00")))      # no offset

    def test_9_a_title_with_no_row_gives_a_line_with_no_ticket_and_no_envelope(self):
        out = lines(detail(title="no row here", head_ref="feature/x"))
        self.assertEqual([e["name"] for e in out], ["MERGE_CONFLICT"])      # not vacuous: the line exists
        self.assertIsNone(out[0]["ticket"])
        self.assertTrue(all(github_lines.envelope(e) is None for e in out))

    def test_10_engine_events_keep_the_order_of_two_conflicts_and_drop_nothing(self):
        out = lines(detail(), detail(head_sha=H2), detail(number=2517, title="Row 1713 fix", head_ref="team-cap-1713-27-11"))
        self.assertEqual(merge_path.engine_events(out), [merge_path.merge_failed(H, "conflict", "1712"), merge_path.merge_failed(H2, "conflict", "1712"),
                                                         merge_path.merge_failed("b" * 40, "conflict", "1713")])

    def test_11_a_conflict_clears_a_pass_of_the_same_head_so_the_merge_is_not_tested(self):
        passed = {"name": "MERGIFY_RESULT", "check": merge_path.COMBINED, "head_sha": H, "result": "pass", "ticket": "1712"}
        merged = {"name": "MERGED", "head_sha": H, "ticket": "1712", "evidence": "m" * 40, "time": "t", "actor": "a", "outside_pipeline": False}
        self.assertFalse(merge_path.engine_events([passed, merged])[0]["sha_mismatch"])      # control: the pass alone makes the merge tested
        ev = merge_path.engine_events([passed, lines(detail())[0], merged])
        self.assertEqual([e["type"] for e in ev], ["MERGE_FAILED", "MERGED"])
        self.assertTrue(ev[-1]["sha_mismatch"])


if __name__ == "__main__":
    unittest.main()
