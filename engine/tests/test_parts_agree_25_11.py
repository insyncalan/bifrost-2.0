"""25-11 06:25, the Head (M19899, FINAL, safe side): MERGED is refused while PART_COUNT_CHANGED, or a PARTS_SET with another y, left 'titles and row disagree' (INV:95-96), until PARTS_SET names the parts again. READING: a PARTS_SET after the
event PART_COUNT_CHANGED names them (whatever its y); after a PARTS_SET that changed y it is the next one with the same y. A door check: an old log's merge folds. LIMIT: a y lowered to the parts already merged with a part open
has no PARTS_SET that fits ('its parts are settled', n09): it stays refused until y is raised and named."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
SAYS = "part count changed: titles and row disagree"


def parts(t, x, y):
    return t.refused("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T-n" if y > 1 else None})


def part2(t):
    t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
    t.green(H2, (*REQ, "Scan"))
    t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


class Agree(unittest.TestCase):
    def test_another_y_refuses_the_merge_until_the_parts_are_named_again(self):
        for y in (3, 4):
            t = XT(6, parts=(1, 2))
            self.assertIsNone(parts(t, 1, y))
            for _ in (1, 2):
                self.assertIn(SAYS, t.refused("Head", dict(MERGE)) or "")
            self.assertEqual((t.s["stage"], t.s["blocked_by"]), (5, SAYS))
            self.assertIsNone(parts(t, 1, y + 1))                                                       # changed again
            self.assertIn(SAYS, t.refused("Head", dict(MERGE)) or "")
            self.assertIsNone(parts(t, 1, y + 1))
            self.assertIsNone(t.s["blocked_by"])
            self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_the_event_itself(self):
        for y in (2, 3):
            t = XT(6, parts=(1, 2))
            t.do("CI", {"kind": "PART_COUNT_CHANGED"})
            t.do("CI", {"kind": "HEADER_EDITED"})
            self.assertIn(SAYS, t.refused("Head", dict(MERGE)) or "")
            self.assertIsNone(parts(t, 1, y))
            self.assertIsNone(t.s["blocked_by"])
            self.assertIsNone(t.refused("Head", dict(MERGE)), y)

    def test_it_holds_through_the_row_s_way_down_and_up(self):
        t = XT(6, parts=(1, 2))
        parts(t, 1, 3)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, (*REQ, "Scan"))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")
        self.assertEqual(t.s["blocked_by"], SAYS)
        parts(t, 1, 3)
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))

    def test_the_open_part_of_a_partial_row(self):
        t = XT(7, parts=(1, 2))
        part2(t)
        parts(t, 2, 3)
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})                                          # a later void hides the line: the row still says it
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertTrue(t.s["blocked_by"].startswith("PARTIAL") and t.s["blocked_by"].endswith(SAYS), t.s["blocked_by"])
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")
        parts(t, 2, 3)
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))
        t = XT(7, parts=(1, 2))                                                                         # y lowered to what is merged, a part open: never two parts merged of one
        part2(t)
        self.assertIsNone(parts(t, 1, 1))
        self.assertIn("disagree", t.refused("Head", dict(MERGE, head=H2)) or "")
        self.assertIn("settled", parts(t, 1, 1) or "")
        self.assertIsNone(parts(t, 2, 2))
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")
        self.assertIsNone(parts(t, 2, 2))
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))

    def test_the_same_parts_named_once_more_and_the_first_naming_refuse_nothing(self):
        t = XT(6)
        self.assertIsNone(parts(t, 1, 2))
        self.assertIsNone(t.refused("Head", dict(MERGE)))
        t = XT(6, parts=(1, 2))
        parts(t, 1, 2)
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_an_old_log_folds(self):
        t = XT(6, parts=(1, 2))
        parts(t, 1, 3)
        self.assertEqual(len(t.E.decide(t._st, "Head", dict(MERGE), t.ts + 1, fold=True)["context"]["parts"]["merged"]), 1)


if __name__ == "__main__":
    unittest.main()
