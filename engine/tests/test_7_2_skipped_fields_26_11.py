"""26-11, box 7.2 (build plan line 140: "mismatches listed, not hidden"). Two stored fields that importer.verify did not compare after title and src (b4a66b6), found by reading the
MIGRATED and MERGE_FACT_IMPORTED folds (core.mjs:1176-1212, 1213-1224) against verify (importer.py:308-349 on ce7c6a2):
S1 imported.old_stage: the old ledger's own stage id (5 and 6 kept apart, read by drops() for the HAND-OVER report). Old 5 and old 6 both show as 4 (or 5) now, so a copy that says 6 for a row
   imported at 5 listed nothing: it is now listed as (row, "old_stage", copy, stored), once, and only when the stage line does not already list the row.
S2 merged.pr: the PR the merge fact recorded (from pr, else the last of prs). A copy whose prs names another PR (pr empty) listed nothing: now (row, "merged.pr", copy, stored).
Exact lists, no assert loosened elsewhere."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer  # noqa: E402
from xhelpers import XE  # noqa: E402
from test_importer_7_1_7_2 import ROWS  # noqa: E402

TS = 1_700_000_000
BASE = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "stage": 2}


def imported(*rows):
    con = db.migrate(db.connect())
    out = importer.import_rows(con, list(rows), "c.json", TS, XE)
    assert out["rejected"] == [], out["rejected"]
    return con


def mism(con, *rows):
    return importer.verify(con, list(rows), XE)["mismatches"]


class OldStage(unittest.TestCase):
    def test_old_5_read_back_as_old_6_is_listed(self):
        con = imported(dict(BASE, stage=5))
        self.assertEqual(mism(con, dict(BASE, stage=5)), [])
        self.assertEqual(mism(con, dict(BASE, stage=6)), [("9", "old_stage", 6, 5)])

    def test_old_6_read_back_as_old_5_with_a_green_read_is_listed(self):
        con = imported(dict(BASE, stage=6, read_green_head=True))
        self.assertEqual(mism(con, dict(BASE, stage=6, read_green_head=True)), [])
        self.assertEqual(mism(con, dict(BASE, stage=5, read_green_head=True)), [("9", "old_stage", 5, 6)])

    def test_a_stage_that_shows_otherwise_is_one_stage_line_not_two(self):
        con = imported(dict(BASE, stage=5))
        self.assertEqual(mism(con, dict(BASE, stage=2)), [("9", "stage", 2, 4)])

    def test_the_fictional_copy_lists_no_old_stage(self):
        con = imported(*ROWS)
        self.assertEqual([m for m in mism(con, *ROWS) if m[1] in ("old_stage", "merged.pr")], [])


class MergedPr(unittest.TestCase):
    ROW = dict(BASE, stage=7, pr="", prs=[11])

    def test_another_pr_in_prs_is_listed(self):
        con = imported(self.ROW)
        self.assertEqual(mism(con, self.ROW), [])
        self.assertEqual(mism(con, dict(self.ROW, prs=[11, 12])), [("9", "merged.pr", 12, 11)])

    def test_a_changed_pr_is_listed_as_pr_and_as_merged_pr(self):
        row = dict(BASE, stage=7, pr=11)
        con = imported(row)
        self.assertEqual(mism(con, row), [])
        self.assertEqual(mism(con, dict(row, pr=12)), [("9", "pr", 12, 11), ("9", "merged.pr", 12, 11)])

    def test_a_released_row_with_an_unknown_pr_against_a_copy_that_names_one(self):
        row = dict(BASE, stage=8, pr="", prs=[], tagged=True, release="1.3.5")
        con = imported(row)
        self.assertEqual(mism(con, row), [])
        self.assertEqual(mism(con, dict(row, prs=[40])), [("9", "merged.pr", 40, None)])


if __name__ == "__main__":
    unittest.main()
