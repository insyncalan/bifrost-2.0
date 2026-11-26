"""26-11, Lang (job s3test, head 6a3ee89): scenario S3 of Lang's read of F1 (r4-rep), "changed then back", pinned. Named by no test before this file
(Lang-skeptic-b4a66b6-26-11.md: "S3 merge (INV:96 FINAL, N8 Alan 25-11 14:31) named by no test").
The row: L(7) (part 1 merged by PR 2100), PRE = the parts named 1 of 2, PR 2300 opened and closed unmerged. Then:
PARTS_SET 1/2, PART_COUNT_CHANGED, PARTS_SET 1/1, PART_COUNT_CHANGED, PARTS_SET 1/2, PR 2500 opened, reads and checks green, MERGED.
On 6a3ee89 the merge goes through (stage 6, parts merged 2100 and 2500), live and rebuilt. On d3b871ea (before cd5bdba, the s71 N8 rework + F1) it was refused at 5.
The rulings it rests on (quoted):
- INV:96 (build/CHECKLIST.md:387 of 6a3ee89): "INV:96, the Head 06:25 (M19899, FINAL, safe side): MERGED is refused while PART_COUNT_CHANGED, or a PARTS_SET
  with another y, left 'titles and row disagree', until PARTS_SET names the parts again; the row says so, PARTIAL rows too. READING: after the event the
  next PARTS_SET names them; after a PARTS_SET with another y the next one with the same y."
  Here each count change (1/2 -> 1/1, 1/1 -> 1/2) comes right after the event, so that PARTS_SET names the parts again: nothing is left disagreeing.
- N8 (alan-answers-14-31-25-11.md, item 5): "N8: yes, no second naming when no PR was open and nothing merged since."
  Between the namings no PR was open (PR 2300 closed before) and nothing merged: no second naming is owed.
NOTE: the code that lets S3 through is cd5bdba's F1 line at PARTS_SET (`s.named.told`) and the PART_COUNT_CHANGED line that sets it; cd5bdba's CHECKLIST
entry (CHECKLIST.md:969) lands it with Q1 = B, Q2 = B, F3 = C, new map = A, "all PROVISIONAL". S3 itself names no PR-closed drop at the end (Q1)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from test_f1_lang_26_11 import N, OPEN, PCC, PRE, SAYS, UP  # noqa: E402
from xhelpers import H2  # noqa: E402

MERGE = ("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})


class S3ChangedThenBack(unittest.TestCase):
    def test_s3_each_change_told_then_the_merge_goes_through(self):
        t = L(7)
        for by, ev in (*PRE, N(1, 2), PCC, N(1, 1)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertIsNone(t.s["flags"].get("disagree"))                 # INV:96 READING: after the event the next PARTS_SET names them (here a drop to 1 of 1)
        for by, ev in (PCC, N(1, 2)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertIsNone(t.s["flags"].get("disagree"))                 # and back to 1 of 2, again right after the event
        for by, ev in (OPEN(2500, H2), *UP(H2)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertNotIn(SAYS, t.s["blocked_by"] or "")
        self.assertEqual(t.s["stage"], 5)
        self.assertIsNone(t.do(*MERGE[:1], dict(MERGE[1])))
        self.assertEqual(t.s["stage"], 6)
        self.assertEqual([str(p["pr"]) for p in t.s["parts"]["merged"]], ["2100", "2500"])
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["stage"], 6)


if __name__ == "__main__":
    unittest.main()
