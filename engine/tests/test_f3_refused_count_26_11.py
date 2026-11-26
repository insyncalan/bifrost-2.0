"""26-11, F3 (r4-rep, MED), RULED C (Wanda 26-11 04:53, WO-M22290, PROVISIONAL, ALAN; listed for the Human with A and B as the alternatives):
keep as built. D4 counts per row and R3 (ALAN 25-11 12:47) counts refusals, so a refused merge that took the row DOWN from 5 (any way down: a dirty state,
a red, a CHANGES read, a close) stays in the row count until LOOP_RESOLVED, also across a new PR; a refusal followed directly by MERGED ends with the stage
(rollout 3.2: success, the row was never sent back). These tests pin both outcomes.
LIMIT: only the ways down named here are run (dirty, close); red and CHANGES are pinned by test_repairs_r_25_11 (test_refused_merges_are_not_forgotten)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_repairs_r_25_11 import merge, state, up  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

ESC = "escalated to Head"


def refused(t, head):
    t.do("Head", {"kind": "MERGE_REFUSED", "head": head, "reason": "r"})


def opened(t, pr, head):
    return t.refused("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


class TakenDownItStays(unittest.TestCase):
    def test_same_pr_refused_dirty_refused_is_escalated(self):
        t = XT(6)
        refused(t, H1)
        state(t, "dirty")
        up(t, H1)
        refused(t, H1)
        self.assertIn(ESC, t.s["blocked_by"])
        self.assertIsNotNone(merge(t, H1))

    def test_refused_then_closed_then_a_new_pr_refused_is_escalated(self):
        for dirty in (False, True):
            t = XT(6)
            refused(t, H1)
            if dirty:
                state(t, "dirty")
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            self.assertIsNone(opened(t, 2300, H2), dirty)
            up(t, H2)
            refused(t, H2)
            self.assertIn(ESC, t.s["blocked_by"] or "", dirty)
            self.assertIsNotNone(merge(t, H2), dirty)


class MergedItEnds(unittest.TestCase):
    def test_refused_merged_reverted_refused_merges_without_dirty(self):
        t = XT(6)
        refused(t, H1)
        self.assertIsNone(merge(t, H1))
        t.do("CI", {"kind": "PR_REVERTED"})
        up(t, H1)
        refused(t, H1)
        self.assertNotIn(ESC, t.s["blocked_by"] or "")
        self.assertIsNone(merge(t, H1))


if __name__ == "__main__":
    unittest.main()
