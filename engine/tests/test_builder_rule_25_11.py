"""25-11 07:17, the Head (M20044, M20045, M20048), PROVISIONAL, to the Human 08:00; Lang's list 13. (5) who fixed the change in a PR that did not merge reads no later PR of the row, on another head either (a reader never approves their own change). (6) the same for
a builder of whom a push is on the row (the PR opened, or pushed to, while they were its builder), replaced before the next PR is opened; a builder of whom no push is on the row may read (it touches ruling 11's STAGE_RETURN part). (7) a revert frees the
slot: a PR with a new number may be opened after PR_REVERTED. A merged part is another change. Door checks, MERGED's too: an old log folds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

H3, H4 = "c" * 40, "d" * 40


def merge(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})


def up(t, head, reader):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    r = t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return r


def opened(t, pr, head):
    return t.refused("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


def builder(t, who):
    t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})


class Barred(unittest.TestCase):
    def test_5_the_fixer_on_another_head_of_another_pr(self):
        for who, ok in (("r2", False), ("@R2", False), ("r8", True)):
            t = XT(4)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
            for pr, head in ((2300, H3), (2400, H4)):
                t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                self.assertIsNone(opened(t, pr, head))
            self.assertEqual(up(t, H4, who) is None, ok, who)

    def test_5_a_read_stored_by_older_code_carries_no_merge(self):
        t = XT(6)
        t._st["context"]["pr"]["past"] = [{"number": 9, "heads": [H3], "who": ["reader-1"], "pushed": ["reader-1"]}]
        self.assertIn("different reader", merge(t, H1) or "")
        t._st["context"]["pr"]["past"][0]["merged"] = True
        self.assertIsNone(merge(t, H1))

    def test_6_a_builder_who_opened_the_pr_or_pushed_to_it(self):
        for who, ok in (("fde-9", False), ("fde-7", False), ("fde-5", False), ("r8", True)):
            t = XT(4)                                                                                  # fde-9 is its builder when it is opened
            builder(t, "fde-7")
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})                                  # fde-7 pushes
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            builder(t, "fde-5")
            self.assertIsNone(opened(t, 2300, H3))
            self.assertEqual(up(t, H3, who) is None, ok, who)

    def test_6_a_builder_of_whom_no_push_is_on_the_row(self):
        t = XT(2)                                                                                      # fde-9, replaced before any PR
        builder(t, "fde-7")
        self.assertIsNone(opened(t, 2100, H1))
        self.assertIsNone(up(t, H1, "fde-9"))
        t = XT(4)
        builder(t, "fde-7")                                                                            # in place while it is open, and no push
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        builder(t, "fde-6")                                                                            # while it is closed
        builder(t, "fde-5")
        self.assertIsNone(opened(t, 2300, H3))
        for who in ("fde-7", "fde-6"):
            u = XT(4)
            builder(u, "fde-7")
            u.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            builder(u, "fde-6")
            builder(u, "fde-5")
            opened(u, 2300, H3)
            self.assertIsNone(up(u, H3, who), who)

    def test_6_a_push_of_the_time_before_last_and_a_pure_merge_is_no_push(self):
        for who, ok in (("fde-9", False), ("fde-7", True)):
            t = XT(4)
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            builder(t, "fde-6")
            opened(t, 2100, H2)
            builder(t, "fde-7")
            t.do("CI", {"kind": "NEW_COMMIT", "head": H4, "size": 9, "pure_merge_of_main": True})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            builder(t, "fde-5")
            opened(t, 2300, H3)
            self.assertEqual(up(t, H3, who) is None, ok, who)

    def test_a_merged_part_is_another_change(self):
        for who in ("r2", "fde-9"):
            t = XT(4, parts=(1, 2))
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
            up(t, H2, "r8")
            self.assertIsNone(merge(t, H2))
            builder(t, "fde-7")
            self.assertIsNone(opened(t, 2200, H3))
            self.assertIsNone(up(t, H3, who), who)
            self.assertIsNone(merge(t, H3), who)

    def test_an_old_log_folds(self):
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        opened(t, 2300, H3)
        self.assertIsNotNone(up(t, H3, "r2"))
        st = t.E.decide(t._st, "FDE", {"kind": "READ_APPROVE", "head": H3, "actor": "r2", "points": list(POINTS)}, t.ts + 1, fold=True)
        st = t.E.decide(st, "CI", {"kind": "MERGE_STATE", "state": "clean"}, t.ts + 2, fold=True)
        self.assertEqual(t.E.decide(st, "Head", {"kind": "MERGED", "head": H3, "merge_sha": "x"}, t.ts + 3, fold=True)["context"]["stage"], 6)


class Slot(unittest.TestCase):
    def test_7_a_revert_frees_the_slot(self):
        t = XT(7)
        self.assertIsNotNone(opened(t, 2300, H2))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertIsNone(opened(t, 2300, H2))
        self.assertEqual((t.s["pr"]["number"], t.s["read"], t.s["ci_scan"], t.s["merged"]), (2300, None, None, None))
        self.assertIsNotNone(up(t, H2, "fde-9"))
        self.assertIsNone(up(t, H2, "r9"))
        self.assertIsNone(merge(t, H2))

    def test_7_or_the_same_pr_goes_on(self):
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertIsNone(up(t, H1, "r9"))
        self.assertIsNone(merge(t, H1))
        self.assertIsNotNone(opened(t, 2300, H2))                                                     # merged again: the slot is taken

    def test_7_an_open_pr_that_was_not_reverted_keeps_it(self):
        self.assertIn("still open", opened(XT(5), 2300, H2) or "")
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED"})
        opened(t, 2300, H2)
        self.assertIn("still open", opened(t, 2400, H3) or "")


if __name__ == "__main__":
    unittest.main()
