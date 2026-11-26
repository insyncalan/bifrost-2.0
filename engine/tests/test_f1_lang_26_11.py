"""26-11, Lang's read of F1 (r4-rep): PART_COUNT_CHANGED between namings, the last naming with a closed PR, part 1 merged. The live fold and the rebuild must land on the same stage, and where the head d3b871ea lands.
Ships: the RESULT.md case and the count changed twice, each change told by the event (both land 7 on d3b871ea; on s71 without the 2 F1 lines they land 2).
Held: a PR opened since the event, or a merge reverted after it: the next PARTS_SET with another count is NOT the one the event told (d3b871ea sets the disagreement; the 2 F1 lines alone on d3b871ea let it through)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ  # noqa: E402

SAYS = "titles and row disagree"
H3 = "c" * 40
PCC = ("CI", {"kind": "PART_COUNT_CHANGED"})
CLOSE = ("CI", {"kind": "PR_CLOSED_UNMERGED"})
SHIP = (("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True}))


def N(x, y):
    return ("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T9" if y > 1 else None})


def OPEN(pr, head):
    return ("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


def UP(h):
    return (("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}), ("CI", {"kind": "CI_SCAN_GREEN", "head": h}),
            *(("CI", {"kind": "CHECK_GREEN", "name": n, "head": h}) for n in (*REQ, "Scan")),
            ("FDE", {"kind": "READ_APPROVE", "head": h, "actor": "r9", "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"}))


PRE = (N(1, 2), OPEN(2300, H2), CLOSE)                                          # from L(7): part 1 merged (PR 2100), a second PR closed unmerged


class Ships(unittest.TestCase):
    def ships(self, steps):
        t = L(7)
        for by, ev in (*PRE, *steps):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertNotIn(SAYS, t.s["blocked_by"] or "")
        self.assertEqual(t.s["stage"], 6)
        for by, ev in SHIP:
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertIsNone(t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": t.ts + 60}))
        self.assertEqual(t.s["stage"], 7)
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["stage"], 7)

    def test_the_result_case(self):
        self.ships((N(1, 2), PCC, N(1, 1)))

    def test_the_count_changed_twice_each_time_told(self):
        self.ships((N(1, 2), PCC, N(1, 3), PCC, N(1, 1)))


class Held(unittest.TestCase):
    def test_a_pr_opened_and_closed_after_the_event(self):
        t = L(7)
        for by, ev in (*PRE, N(1, 2), PCC, OPEN(2400, H3), CLOSE, N(1, 3), OPEN(2500, H2), *UP(H2)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertIn(SAYS, t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}) or "")
        self.assertTrue(t.rebuilt_equal())

    def test_a_revert_after_the_event(self):
        t = L(7)
        for by, ev in (*PRE, N(1, 2), PCC, ("CI", {"kind": "PR_REVERTED"}), N(1, 1)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertEqual(t.s["flags"].get("disagree"), "set")
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
