"""Row 2275 AP4 (repo half): gate id builder_tests (stage 2) is known to gate_results, and the count pins are 16 gates, {1: 3, 2: 4, 3: 5, 4: 2, 5: 1, 6: 1}."""
import collections
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import gate_results as gr  # noqa: E402

NOW = 1700000000
ROW = {"gate_results": {"lint": {"result": "pass", "at": NOW, "basis": "kept"}}}


class BuilderTestsGate(unittest.TestCase):
    def test_builder_tests_is_a_known_gate_and_never_a_false_pass(self):
        self.assertEqual(gr.STAGE_OF["builder_tests"], 2)
        self.assertEqual(len(gr.STAGE_OF), 16)
        self.assertEqual(len(gr.GATE_IDS), 16)
        self.assertEqual(dict(collections.Counter(gr.STAGE_OF.values())), {1: 3, 2: 4, 3: 5, 4: 2, 5: 1, 6: 1})
        new, notes = gr.results_patch(ROW, {"builder_tests": {"result": "pass", "basis": "b"}}, NOW)
        self.assertEqual(notes, [])
        self.assertEqual(new["builder_tests"]["result"], "pass")
        self.assertEqual(new["lint"]["basis"], "kept")      # other gates stay
        new, notes = gr.results_patch(ROW, {"builder_tests": {"result": "pass", "error": "boom"}}, NOW)
        self.assertEqual(new["builder_tests"]["result"], "not_checked")
        self.assertTrue(new["builder_tests"]["basis"].startswith("not checked: the read errored"))
        new, notes = gr.results_patch(ROW, {"builder_tests": {"result": "maybe"}}, NOW)
        self.assertEqual(new["builder_tests"]["result"], "not_checked")
        new, notes = gr.results_patch(ROW, {"builder_tests_x": {"result": "pass"}}, NOW)
        self.assertIsNone(new)
        self.assertTrue(notes[0].startswith("REFUSED: "))


if __name__ == "__main__":
    unittest.main()
