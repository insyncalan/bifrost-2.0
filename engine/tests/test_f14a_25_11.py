"""25-11 06:02, Lang's list 10 F14a (normal use): a READ_CHANGES whose head is the documented 8 letters (READ <PR> <sha8>) was taken and never counted; three CHANGES, an approve and MERGED passed with no escalation.
LIMIT: a read of another full head with the same first 8 letters is taken as before (sha8 is the document's form)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402


def changes(t, head, n):
    t.do("FDE", {"kind": "READ_CHANGES", "head": head, "actor": f"r{n}", "points": ["AP1"]})


class F14a(unittest.TestCase):
    def test_the_second_changes_read_escalates_whatever_the_length_of_the_head(self):
        for head in (H1, H1[:8], H1[:12]):
            t = XT(4)
            changes(t, head, 1)
            self.assertIsNone(t.s["loops"]["4"]["escalated"], head)
            changes(t, head, 2)
            self.assertEqual((t.stage, t.s["loops"]["4"]["escalated"]["to"]), (4, "wanda"), head)

    def test_three_changes_an_approve_and_a_merge_do_not_pass(self):
        t = XT(4)
        for n in (1, 2, 3):
            changes(t, H1[:8], n)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1[:8], "actor": "r9", "points": list(POINTS)})
        t.green(H1, [*REQ, "Scan"])
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual((t.stage, t.s["loops"]["4"]["overruns"]), (4, 1))
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))
        t.do("wanda", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "read again"})
        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))

    def test_a_check_of_another_head_is_still_no_run_of_this_stage(self):
        t = XT(3)
        for head in (H2, H2[:8], H1[:6]):                                            # (H1 by its first 7 letters or more is H1 since 25-11 06:25: the model, F14b)
            for _ in range(4):
                t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": head, "cause": "x"})
        self.assertEqual(t.s["loops"], {})


if __name__ == "__main__":
    unittest.main()
