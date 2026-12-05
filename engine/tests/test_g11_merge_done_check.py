"""Row 2062 (G11): the merge done-check gate. A passing check writes the merge event; a failing one writes the failed event and no merge event; the failed event is written once; a check that cannot be read is NOT CHECKED and writes nothing."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import merge_done_check as gate, merge_event as me  # noqa: E402

SHA = "a" * 40
PASS = "Closes allowed"
FAIL = "Part of only"


def merged(ticket="1", pr=7, sha=SHA):
    ev = {"pr": pr, "sha": sha, "merged_by": "mergify[bot]", "ts": 1764500000, "outside_pipeline": False, "title": None}
    return me.build_envelope(ev, {"ticket": ticket}, ticket)


def types(rep):
    return [e["event"]["type"] for e in rep["events"]]


class Gate(unittest.TestCase):
    def run_gate(self, verdict, done=None):
        sent = []
        rep = gate.gate([merged()], lambda env: (verdict, SHA), sent.append, done=done if done is not None else set())
        return rep, sent

    def test_a_passing_check_writes_the_merge_event(self):
        rep, sent = self.run_gate(PASS)
        self.assertEqual([e["event"]["type"] for e in sent], ["MERGED"])
        self.assertEqual(types(rep).count("MERGE_DONE_CHECK_FAILED"), 0)
        self.assertEqual(types(rep), ["MERGED"])

    def test_a_failing_check_emits_the_failed_event_and_no_merge_event(self):
        rep, sent = self.run_gate(FAIL)
        self.assertEqual([e["event"]["type"] for e in sent], ["MERGE_DONE_CHECK_FAILED"])
        self.assertEqual(types(rep).count("MERGED"), 0)
        ev = sent[0]["event"]
        self.assertEqual((ev["pr"], ev["sha"], sent[0]["ticket"]), (7, SHA, "1"))

    def test_a_second_run_writes_the_failed_event_0_times(self):
        done = set()
        _, first = self.run_gate(FAIL, done)
        _, second = self.run_gate(FAIL, done)
        self.assertEqual((len(first), len(second)), (1, 0))

    def test_an_unreadable_check_is_not_checked_and_writes_nothing(self):
        def boom(env):
            raise RuntimeError("no store")
        for name, seam in (("none", lambda e: None), ("text", lambda e: ("NOT_CHECKED pr.diff pending", SHA)), ("empty", lambda e: ("", SHA)), ("exit3", lambda e: 3), ("raise", boom), ("no head", lambda e: PASS)):
            with self.subTest(name):
                sent = []
                rep = gate.gate([merged()], seam, sent.append, done=set())
                self.assertEqual((len(sent), len(rep["events"]), len(rep["not_checked"])), (0, 0, 1))
                self.assertIn("NOT CHECKED", rep["not_checked"][0])

    def test_a_verdict_for_another_head_is_not_checked_and_writes_nothing(self):
        for name, head in (("other sha", "b" * 40), ("none", None), ("short", SHA[:8])):
            for verdict in (PASS, FAIL):
                with self.subTest(name + " " + verdict):
                    sent = []
                    rep = gate.gate([merged()], lambda e: (verdict, head), sent.append, done=set())
                    self.assertEqual((len(sent), len(rep["events"]), len(rep["not_checked"])), (0, 0, 1))
                    self.assertIn("NOT CHECKED", rep["not_checked"][0])

    def test_no_verdict_seam_is_not_checked_and_writes_nothing(self):
        sent = []
        rep = gate.gate([merged()], None, sent.append, done=set())
        self.assertEqual((len(sent), len(rep["events"]), len(rep["not_checked"])), (0, 0, 1))
        self.assertEqual(rep["not_checked"][0], "NOT CHECKED: ticket 1 pr 7: no done-check seam was given, nothing written")
        w = gate.gated_writer(sent.append, None, set())
        with self.assertRaises(gate.GateNotChecked):
            w(merged())
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
