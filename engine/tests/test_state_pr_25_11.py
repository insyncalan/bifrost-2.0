"""25-11 08:48, Lang (M20316), a regression of 3cfc043 against 0715c9e: a MERGE_STATE that is not clean and names its PR in a form that cannot be read ('#41', '41 ', '', 0, an object, a URL) moved nothing, and MERGED was accepted. Only a PR that can be read AND is
another one moves nothing (07:24, FINAL). Not clean with a PR that cannot be read is about this row (the safe side, as on 0715c9e); a clean one so told is refused: no proof. '041' and 41.0 are 41. An old log folds as it did."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
ODD = ("#2100", "2100 ", " 2100", "PR 2100", "", " ", 0, -1, False, True, {"number": 2100}, [2100], "https://github.com/a/b/pull/2100", "2100a", 2100.5, "#99", "99a", {}, "99999999999999999999", 1e20)
MINE = (2100, "2100", "02100", 2100.0, None)
OTHER = (99, "99", "099", 2101, "21000")


class StatePr(unittest.TestCase):
    def test_not_clean_with_a_pr_that_cannot_be_read_is_about_this_row(self):
        for pr in ODD:
            for head in ({}, {"head": H1}, {"head": H1[:8]}):
                t = XT(6)
                t.refused("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": pr, **head})
                self.assertIsNotNone(t.refused("Head", dict(MERGE)), (pr, head))
                self.assertEqual(t.stage, 4, (pr, head))

    def test_clean_with_a_pr_that_cannot_be_read_is_refused(self):
        for pr in ODD:
            t = XT(5)
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
            self.assertIn("pr", t.refused("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr}) or "", pr)
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), pr)

    def test_this_pr_in_every_readable_form(self):
        for pr in MINE:
            t = XT(6)
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": pr})
            self.assertEqual(t.stage, 4, pr)
            t = XT(5)
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr})
            self.assertIsNone(t.refused("Head", dict(MERGE)), pr)

    def test_another_pr_moves_nothing(self):
        for pr in OTHER:
            for state in ("dirty", "clean"):
                t = XT(6)
                t.do("CI", {"kind": "MERGE_STATE", "state": state, "pr": pr})
                self.assertEqual((t.stage, t.s["merge_state"]), (5, "clean"), (pr, state))

    def test_told_early_of_a_coming_head(self):
        for pr, ok in [(x, False) for x in ODD] + [(x, False) for x in MINE] + [(x, True) for x in OTHER]:
            t = XT(6)
            t.refused("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": pr, "head": H2})
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
            self.assertEqual(t.refused("Head", dict(MERGE, head=H2)) is None, ok, pr)

    def test_through_the_ledger_and_on_a_closed_row(self):
        from test_f18_25_11 import CLOSE
        for pr in ("#2100", 0, {"number": 2100}):
            t = L(6)
            t.do("Head", dict(CLOSE))
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": pr})
            t.do("Head", {"kind": "REOPEN"})
            self.assertIsNotNone(t.do("Head", dict(MERGE)), pr)
            self.assertTrue(t.rebuilt_equal())

    def test_an_old_log_folds(self):
        for pr in ODD:
            t = XT(5)
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
            t.E.decide(t._st, "CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr}, t.ts + 1, fold=True)


if __name__ == "__main__":
    unittest.main()
