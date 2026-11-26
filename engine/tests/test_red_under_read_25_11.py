"""Rests on C4, 06:52 (no document line exists). 25-11 11:31, the Head (M20730) to the 06:52 reader's C4, "a red required check under the read ends the read" (CHECKLIST 07:20, test_reader_0652_25_11): a row that stands at In reads with an approved read, held there by its returns or its CHANGES reads, did not lose
the read by a red or skipped check of stage 3: green again and the hold resolved, MERGED was accepted with no new read. A CHANGES read keeps the points it names (it merges nothing)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
READ = {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}
CHANGES = {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}
REDS = [{"kind": k, "name": n, "head": h, "cause": "x"} for k in ("CHECK_RED", "CHECK_SKIPPED") for n in (*REQ, "Scan") for h in (H1, H1[:8])] + [{"kind": "REQUIRED_CHECK_RED"}, {"kind": "REQUIRED_CHECK_SKIPPED"}]


def held(how, t=None):
    """A row held at 4 with an approved read: sent back from 5 twice, or two CHANGES reads."""
    t = t or XT(6 if how == "returns" else 4)
    if how == "returns":                                                                               # two pushes (R3, ALAN 25-11 12:47), the second back to H1
        for head in ("b" * 40, H1):
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
            for n in (*REQ, "Scan"):
                t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
            t.do("FDE", dict(READ, head=head))
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    else:
        for _ in range(2):
            t.do("FDE", dict(CHANGES))
        t.do("FDE", dict(READ))
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


def green(t):
    for n in (*REQ, "Scan"):
        t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


class Red(unittest.TestCase):
    def test_every_red_ends_the_read_of_a_row_held_at_4(self):
        for ev in REDS:
            t = held("returns")
            self.assertEqual((t.stage, t.s["read"]["verdict"]), (4, "APPROVE"))
            t.do("CI", dict(ev))
            self.assertIsNone(t.s["read"], ev)
            green(t)
            self.assertIsNone(t.refused("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"}))
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), ev)
            t.do("FDE", dict(READ))
            self.assertIsNone(t.refused("Head", dict(MERGE)), ev)

    def test_held_by_its_changes_reads_too(self):
        n = 0
        for ev in REDS:
            t = held("changes")
            if t.stage != 4 or not t.s["read"] or t.s["read"]["verdict"] != "APPROVE":
                continue
            n += 1
            t.do("CI", dict(ev))
            self.assertIsNone(t.s["read"], ev)
        self.assertEqual(n, len(REDS))

    def test_a_changes_read_keeps_its_points(self):
        for ev in (REDS[0], {"kind": "REQUIRED_CHECK_RED"}):
            t = XT(4)
            t.do("FDE", dict(CHANGES))
            t.do("CI", dict(ev))
            self.assertEqual((t.s["read"]["verdict"], t.s["read"]["points"]), ("CHANGES", ["AP1"]), ev)

    def test_a_red_of_another_head_or_of_a_check_nobody_requires_takes_nothing(self):
        for ev in ({"kind": "CHECK_RED", "name": REQ[0], "head": "b" * 40, "cause": "x"}, {"kind": "CHECK_RED", "name": "macOS", "head": H1, "cause": "x"}):
            t = held("returns")
            t.do("CI", ev)
            self.assertEqual(t.s["read"]["verdict"], "APPROVE", ev)

    def test_live_and_rebuilt_and_at_a_reopening(self):
        for closed in (False, True):
            t = held("returns", L(6))
            if closed:
                t.do("Head", dict(CLOSE))
            t.do("CI", dict(REDS[0]))
            if closed:
                t.do("Head", {"kind": "REOPEN"})
            self.assertIsNone(t.s["read"], closed)
            self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
