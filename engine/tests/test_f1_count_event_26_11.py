"""26-11, fault F1 of r4-rep (agents-25-11/r4-rep/NOTES-STOP.md, HIGH): a log accepted by base61 (and base67) with PART_COUNT_CHANGED between two namings, the last one made with no PR open (a closed PR), and the part then dropped
to the merged count once: base61 and base67 had the row shipped (stage 7, closed); s71 folds that very log to stage 2, "titles and row disagree". The events stored by base61, base67 and base71 are the same text (r4-rep/rd/db61, db67, db71,
A_True_True.db). The rule the log was written under: after the event PART_COUNT_CHANGED the first PARTS_SET names the parts (INV:96, the Head 25-11 06:25; 07:37; 08:30: test_drop_twice_25_11, test_rulings_0737_25_11)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2  # noqa: E402

SAYS = "titles and row disagree"
NAME_1_OF_2 = ("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
NAME_1_OF_1 = ("Head", {"kind": "PARTS_SET", "x": 1, "y": 1, "follow_up_id": "T9"})
SHIP = (("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True}))


class F1(unittest.TestCase):
    def test_the_log_of_base61_ships_and_folds(self):
        t = L(7)
        for by, ev in (NAME_1_OF_2, ("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}), NAME_1_OF_2, ("CI", {"kind": "PART_COUNT_CHANGED"}), NAME_1_OF_1):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertNotIn(SAYS, t.s["blocked_by"] or "")
        self.assertEqual(t.s["stage"], 6)
        for by, ev in SHIP:
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertIsNone(t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": t.ts + 60}))
        self.assertEqual(t.s["stage"], 7)
        self.assertTrue(t.s["closed"])
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
