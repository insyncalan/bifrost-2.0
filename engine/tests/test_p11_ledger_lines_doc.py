"""P11 B4 and B5 name one ledger file: B4 imports into a NEW EMPTY Bifrost ledger file, B5 (b5-check) runs on a COPY of that file; A2 and check 7 are a dry run on SCRATCH.db.
Text checks on docs/p11-cutover/steps.md, docs/p11-live-steps/runbook.md and check 7 of docs/p11-cutover/b1-preflight.md; nothing is read from a box."""
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
STEPS = (DOCS / "p11-cutover" / "steps.md").read_text(encoding="utf-8").splitlines()
RUNBOOK = (DOCS / "p11-live-steps" / "runbook.md").read_text(encoding="utf-8").splitlines()
PREFLIGHT = (DOCS / "p11-cutover" / "b1-preflight.md").read_text(encoding="utf-8")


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
        for lines in (STEPS, RUNBOOK):
            self.assertIn("`cd engine && python3 -m bifrost.cutover LEDGER.db active-sprint.json --apply`", row(lines, "B4"))

    def test_no_doc_says_cutover_py_is_held_or_not_on_main(self):
        for text in ("\n".join(STEPS), "\n".join(RUNBOOK), PREFLIGHT):
            self.assertNotIn("PR 8 (held)", text)
            self.assertNotIn("not on main", text)
            self.assertNotIn("until PR 8 merges", text)
            self.assertNotIn("PR 8 merged first", text)

    def test_b5_runs_on_a_copy_of_the_b4_file_in_both_docs(self):
        for lines in (STEPS, RUNBOOK):
            r = row(lines, "B5")
            self.assertIn("COPY of B4's LEDGER.db", r)
            self.assertIn("work/b5", r)
            self.assertIn("never opened for write", r)
            self.assertNotIn("same LEDGER.db", r)
        self.assertIn("count must equal the list count", row(STEPS, "B5"))
        self.assertIn("never the `-wal` or `-shm`", row(STEPS, "B5"))
        self.assertIn("never `-wal` or `-shm`", row(RUNBOOK, "B5"))
        for lines in (STEPS, RUNBOOK):
            self.assertIn("B4's file is the NEW EMPTY ledger", row(lines, "B5"))
        self.assertIn("its row count must equal the list count", row(RUNBOOK, "B5"))

    def test_b5_row_says_copy_next_to_b5_in_steps_and_runbook(self):
        for lines in (STEPS, RUNBOOK):
            r = row(lines, "B5")
            self.assertRegex(r, r"b5-check`?[^|]{0,80}COPY|COPY[^|]{0,80}b5-check")

    def test_a2_is_a_dry_run_on_scratch_db(self):
        a2 = row(STEPS, "A2")
        self.assertIn("python3 -m bifrost.cutover SCRATCH.db active-sprint.json", a2)
        self.assertNotIn("LEDGER.db", a2)

    def test_the_runbook_limit_says_what_the_code_does_with_the_ledger(self):
        limit = "\n".join(RUNBOOK).split("## LIMIT added 27-11", 1)[1]
        self.assertNotIn("never opens the ledger", limit)
        self.assertNotIn("refuses tickets already there", limit)
        self.assertIn("opens the ledger read-only", limit)
        self.assertIn("operating rule", limit)

    def test_preflight_check_7_names_scratch_db_for_a2(self):
        part = PREFLIGHT.split("## Checks", 1)[1].split("\n## ", 1)[0]
        hit = [l for l in part.splitlines() if l.startswith("7. (A2) ")]
        self.assertEqual(len(hit), 1, hit)
        c7 = hit[0]
        self.assertIn("python3 -m bifrost.cutover SCRATCH.db active-sprint.json", c7)
        self.assertNotIn("LEDGER.db", c7)
        self.assertIn("The dry run opens the ledger read-only, never writes", c7)
        self.assertNotIn("never opens the ledger", c7)


if __name__ == "__main__":
    unittest.main()
