"""Plan box 2.12 (docs/bifrost-2.0-build-plan-24-11.md:74): PR title check in the MERGE gate. The Head's MERGED of a part carries the PR title
`Row <id> part <x> of <y>: ...`, with x at most y and y equal to the Ledger row's part count (PARTS_SET y). Not in CI: the check needs Ledger data.
A door check on a partial row (PARTS_SET y > 1): an old log's MERGED folds whatever its title. A MERGED that names no title is not checked (test_5, Q1);
a MERGED whose title is null is checked and refused (test_9, Q1).
Each case: a row with PARTS_SET x=1 y=2, PR 2100, all merge evidence on H1 (stage 5), then the Head's MERGED carrying the title."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402
from bifrost.xengine import view  # noqa: E402

ROW = 9
LEDGER_Y = 2


def row_at_merge(title):
    """A partial row (part 1 of 2) at stage 5 with every piece of merge evidence on H1; `title` on the PR (None = no title)."""
    t = XT(2)
    t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": LEDGER_Y, "follow_up_id": "T-next"})
    ev = {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 40}
    if title is not None:
        ev["title"] = title
    t.do("CI", ev)
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
    t.green(H1)
    t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


def merged(title, head=H1, sha="m" * 40):
    ev = {"kind": "MERGED", "head": head, "merge_sha": sha}
    if title is not None:
        ev["title"] = title
    return ev


def merge(t, title):
    return t.refused("Head", merged(title))


def fold(log):
    """Rebuild a row from its log with fold=True, as the Ledger rebuild does; returns the stored state."""
    st = None
    for by, ev, ts in log:
        st = XE.decide(st, by, ev, ts, fold=True)
    return st


class TitleAtMergeGate(unittest.TestCase):
    def check_refused(self, title):
        t = row_at_merge(title)
        self.assertEqual(t.stage, 5, t.s.get("blocked_by"))
        why = merge(t, title)
        self.assertIsNotNone(why, "MERGED was accepted with title %r (Ledger y=%d)" % (title, LEDGER_Y))
        self.assertIn("merge refused: ", why)
        self.assertEqual(t.stage, 5)
        self.assertEqual(t.s["parts"]["merged"], [])

    def test_1_good_title_merges(self):
        title = "Row %d part 1 of %d: first half" % (ROW, LEDGER_Y)
        t = row_at_merge(title)
        self.assertEqual(t.stage, 5, t.s.get("blocked_by"))
        self.assertIsNone(merge(t, title))
        self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2100])

    def test_1b_multi_digit_row_id_merges(self):
        # C6: real row ids have 2 or more digits; the row id in the title is any run of digits
        for row in (74, 1234):
            with self.subTest(row=row):
                title = "Row %d part 1 of %d: x" % (row, LEDGER_Y)
                t = row_at_merge(title)
                self.assertEqual(t.stage, 5, t.s.get("blocked_by"))
                self.assertIsNone(merge(t, title))
                self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2100])

    def test_2_bad_format_refused(self):
        self.check_refused("Part 1/2 of row %d - first half" % ROW)

    def test_2b_bad_format_no_colon_refused(self):
        self.check_refused("Row %d part 1 of %d first half" % (ROW, LEDGER_Y))

    def test_3_x_greater_than_y_refused(self):
        self.check_refused("Row %d part 3 of %d: third half" % (ROW, LEDGER_Y))

    def test_4_y_not_ledger_count_refused(self):
        self.check_refused("Row %d part 1 of 3: first third" % ROW)

    def test_4b_y_smaller_than_ledger_count_refused(self):
        # C5: y must equal the Ledger count from below too: "part 1 of 1" on a 2-part row (x at most y holds, y is 1 not 2)
        self.check_refused("Row %d part 1 of 1: x" % ROW)

    @unittest.expectedFailure
    def test_5_missing_title_refused(self):
        """QUESTION FOR THE HEAD Q1: must every part's MERGED carry a title? Open, so a MERGED with no title key is not checked and this
        case stays an expected failure. If the Head says yes, the guard `e.title !== undefined` goes and the existing partial-merge tests
        that merge with no title need one."""
        self.check_refused(None)

    def test_5b_empty_title_refused(self):
        self.check_refused("")

    def test_6_last_part_merges_after_part_1(self):
        # x equal to y is allowed: part 2 of 2 merges after part 1, and the row reaches 6 with both parts
        t = row_at_merge(None)
        self.assertIsNone(merge(t, "Row %d part 1 of %d: a" % (ROW, LEDGER_Y)))
        self.assertEqual(t.stage, 5)
        t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": LEDGER_Y, "follow_up_id": "T-next"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual(t.stage, 5, t.s.get("blocked_by"))
        self.assertIsNone(t.refused("Head", merged("Row %d part 2 of %d: b" % (ROW, LEDGER_Y), head=H2, sha="n" * 40)))
        self.assertEqual(t.stage, 6)
        self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2100, 2101])

    def test_7_text_before_row_refused(self):
        self.check_refused("xRow %d part 1 of %d: x" % (ROW, LEDGER_Y))

    def test_8_nothing_after_colon_refused(self):
        self.check_refused("Row %d part 1 of %d:" % (ROW, LEDGER_Y))

    def test_9_non_string_title_refused(self):
        """A list, a number, a dict and null as the title are refused. QUESTION FOR THE HEAD Q1: null pins the patch's current behaviour: a
        MERGED whose title key is present but null is checked (the guard is `e.title !== undefined`) and refused, while a MERGED with no
        title key is not checked (test_5). If the Head answers Q1 so that an absent title is allowed, the Head says whether null means
        absent; then this null case changes with it."""
        for title in (["Row %d part 1 of %d: x" % (ROW, LEDGER_Y)], 5, {"t": "Row 9 part 1 of 2: x"}):
            with self.subTest(title=title):
                self.check_refused(title)
        with self.subTest(title=None):
            # C7: the key is present with the value null (merged(None) would leave the key out)
            t = row_at_merge(None)
            self.assertEqual(t.stage, 5, t.s.get("blocked_by"))
            ev = merged(None)
            ev["title"] = None
            why = t.refused("Head", ev)
            self.assertIsNotNone(why, "MERGED was accepted with title null (Ledger y=%d)" % LEDGER_Y)
            self.assertIn("merge refused: the PR title is not ", why)
            self.assertEqual(t.stage, 5)
            self.assertEqual(t.s["parts"]["merged"], [])

    def test_10_old_log_with_bad_title_folds_at_the_same_stage(self):
        # an old log whose MERGED has a bad title (refused at the door today) rebuilds with fold=True: accepted, at the same stage and
        # with the same merged parts as the same log with a good title
        bad, good = "Row %d part 3 of 3 - no colon" % ROW, "Row %d part 1 of %d: a" % (ROW, LEDGER_Y)
        t = row_at_merge(None)
        self.assertIsNotNone(merge(t, bad))
        ts = t.ts + 60
        got = view(fold(t.log + [("Head", merged(bad), ts)]))
        want = view(fold(t.log + [("Head", merged(good), ts)]))
        self.assertEqual(got["stage"], want["stage"])
        self.assertEqual(got["stage"], 5)
        self.assertEqual([p["pr"] for p in got["parts"]["merged"]], [2100])
        self.assertEqual(got["parts"], want["parts"])


if __name__ == "__main__":
    unittest.main()
