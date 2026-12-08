"""P2 R7 (ticket 1807): the Build data row reader classes every Build ticket: fresh, stale, no_branch, duplicate_branch, changes_requested, or not_checked."""
import builtins
import time
import unittest
from unittest import mock

from bifrost import build_progress as bp


def row(ticket, branch=None, pr=None, plus=0, minus=0, files=0, review=None, started=False):
    return {"ticket": ticket, "branch": branch, "pr": pr, "entered": 1, "build_started": started, "plus": plus, "minus": minus,
            "files": files, "last_commit": "x", "status": "Build", "review": review}


class Classes(unittest.TestCase):
    def test_a_branch_with_lines_written_is_fresh(self):
        got = bp.build_progress_data([row(1, "b1", pr=10, plus=40, minus=2, files=3), row(2, "b2", started=True, plus=5)])
        self.assertEqual(got, {1: "fresh", 2: "fresh"})

    def test_no_new_lines_since_the_last_row_is_stale(self):
        got = bp.build_progress_data([row(1, "b1", pr=10, plus=40, minus=2), row(2, "b2", pr=11, plus=9)], previous={1: 42, 2: 5})
        self.assertEqual(got, {1: "stale", 2: "fresh"})

    def test_no_branch_is_classed_no_branch(self):
        self.assertEqual(bp.build_progress_data([row(1, None, plus=9), row(2, "", pr=3)]), {1: "no_branch", 2: "no_branch"})

    def test_two_tickets_on_one_branch_are_duplicate_branch(self):
        got = bp.build_progress_data([row(1, "same", pr=1, plus=3), row(2, "same", pr=2, plus=4), row(3, "other", pr=3, plus=1)])
        self.assertEqual(got, {1: "duplicate_branch", 2: "duplicate_branch", 3: "fresh"})

    def test_changes_requested_is_classed(self):
        got = bp.build_progress_data([row(1, "b1", pr=10, plus=40, review="CHANGES_REQUESTED")])
        self.assertEqual(got, {1: "changes_requested"})

    def test_an_unread_row_is_not_checked_never_a_class(self):
        self.assertEqual(bp.build_progress_data([row(1, "b1", pr=1, plus=3), None, {"ticket": 3}]), {1: "fresh", 3: "not_checked"})
        self.assertEqual(bp.build_progress_data([row(1, "b1", pr=1, plus=None)]), {1: "not_checked"})
        self.assertIsNone(bp.build_progress_data(None))


class Today(unittest.TestCase):
    def test_twelve_build_tickets_get_one_class_each(self):
        rows = [row(1, "a", pr=1, plus=10), row(2, "b", pr=2, plus=10), row(3, None), row(4, "d", pr=4, plus=7),
                row(5, "e", pr=5, plus=7, review="CHANGES_REQUESTED"), row(6, "f", started=True, plus=1),
                row(7, "g", pr=7, plus=3), row(8, "dup", pr=8, plus=2), row(9, "dup", pr=9, plus=2),
                row(10, "j", pr=10, plus=20), row(11, "k", pr=11, plus=5), row(12, "l", pr=12, plus=6)]
        got = bp.build_progress_data(rows, previous={2: 10, 4: 3, 7: 3})
        self.assertEqual(len(got), 12)
        self.assertEqual(sorted(got), list(range(1, 13)))
        self.assertTrue(all(c in bp.PROGRESS_CLASSES for c in got.values()))
        self.assertEqual(got[2], "stale")
        self.assertEqual(got[7], "stale")
        self.assertEqual(got[3], "no_branch")
        self.assertEqual(got[5], "changes_requested")
        self.assertEqual((got[8], got[9]), ("duplicate_branch", "duplicate_branch"))
        self.assertEqual(got[1], "fresh")


class Pure(unittest.TestCase):
    def test_the_gather_writes_nothing(self):
        rows = [row(1, "b1", pr=1, plus=3), row(2, "b1", pr=2, plus=4)]
        before = repr(rows)
        with mock.patch.object(builtins, "open", side_effect=AssertionError("open")), \
                mock.patch.object(time, "time", side_effect=AssertionError("clock")), \
                mock.patch("pathlib.Path.write_text", side_effect=AssertionError("write")):
            bp.build_progress_data(rows, previous={1: 3})
        self.assertEqual(repr(rows), before)


if __name__ == "__main__":
    unittest.main()
