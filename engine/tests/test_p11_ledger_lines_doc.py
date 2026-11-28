"""P11 B4 and B5 name one ledger file: B4 imports into a NEW EMPTY Bifrost ledger file, B5 (b5-check) runs on that same file.
Text checks on docs/p11-cutover/steps.md and docs/p11-live-steps/runbook.md; nothing is read from a box."""
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
STEPS = (DOCS / "p11-cutover" / "steps.md").read_text(encoding="utf-8").splitlines()
RUNBOOK = (DOCS / "p11-live-steps" / "runbook.md").read_text(encoding="utf-8").splitlines()


def row(lines, key):
    hit = [l for l in lines if l.startswith("| " + key + " |")]
    assert len(hit) == 1, (key, hit)
    return hit[0]


class LedgerLines(unittest.TestCase):
    def test_b4_names_a_new_empty_file_in_both_docs(self):
        for lines in (STEPS, RUNBOOK):
            r = row(lines, "B4")
            self.assertIn("NEW EMPTY Bifrost ledger file", r)
            self.assertIn("never the snapshot copy", r)
            self.assertIn("never the tower's live ledger", r)

    def test_b5_runs_on_the_same_file_in_both_docs(self):
        for lines in (STEPS, RUNBOOK):
            r = row(lines, "B5")
            self.assertIn("that same LEDGER.db of B4", r)
            self.assertIn("count", r)

    def test_a2_does_not_use_a_scratch_db(self):
        a2 = row(STEPS, "A2")
        self.assertNotIn("SCRATCH.db", a2)
        self.assertIn("NEW empty Bifrost ledger file of B4", a2)


if __name__ == "__main__":
    unittest.main()
