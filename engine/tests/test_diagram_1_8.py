"""The stage diagram is generated from the rulesets: the committed file equals a fresh run, and it carries every gate and every voided_by line."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import diagram, rulesets  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class Diagram(unittest.TestCase):
    def test_the_committed_file_is_what_the_rulesets_generate(self):
        self.assertEqual((ROOT / "diagrams" / "stages.mmd").read_text(encoding="utf-8"), diagram.mermaid(), "run: python3 -m bifrost.diagram > diagrams/stages.mmd")

    def test_it_carries_all_eight_gates_and_all_44_voids(self):
        text = diagram.mermaid()
        rs = rulesets.load_all()
        for g in rs:
            self.assertIn(f"[{g}]", text)
        self.assertEqual(sum(1 for line in text.splitlines() if "void by" in line), 47)      # moved with A19 (Wanda 26-11 06:22): 44 -> 43 (NAMED_TEST_FLAKY of CI_SCAN is a not_voided_by line now); moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): 43 -> 47 (+4 "stays" lines of DONE and TAG)
        self.assertEqual(sum(len(r["voided_by"]) for r in rs.values()), 47)                   # moved with A19 (Wanda 26-11 06:22): 44 -> 43; moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): 43 -> 47

    def test_a_changed_ruleset_changes_the_diagram(self):
        rs = rulesets.load_all()
        rs["LINT"]["voided_by"][0]["to_stage"] = 1
        self.assertNotEqual(diagram.mermaid(rs), diagram.mermaid())


if __name__ == "__main__":
    unittest.main()
