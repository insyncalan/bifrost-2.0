"""Row 2334: in tools/pr_link_merged.py a row that already holds one of its 2+ named merged PRs is already linked: one listed line, no write, rc 0 (Romanoff WO-M68862).
Still fatal (rc 2, nothing written in the run): the row holds a PR that is not among the named ones; the row holds no PR and 2+ PRs name it; one PR naming 2 rows.
Order (Romanoff WO-M68870): the window check first, then the single-PR stage rule (stage 2 to 4; any other stage is listed, not fatal).
Fixtures of test_defect_2196 only: a fake KV bucket and fake PR lists; no network, no live KV. APs claimed: AP1 to AP3, AP6, AP8, AP9 (AP4, AP5, AP7 are test_defect_2196 tests, unchanged)."""
import inspect
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_defect_2196 as t96  # noqa: E402
from test_defect_2196 import Base, fk, pr, row  # noqa: E402


def fatal_line(err, *words):
    return any(l.startswith("NOT CHECKED") and all(re.search(r"\b%s\b" % re.escape(w), l) for w in words) for l in err.splitlines())


class MultiPr(Base):
    def test_a_row_holding_one_of_its_named_prs_is_already_linked(self):      # AP1: 1 line, 0 writes, rc 0, dry and --apply
        k = fk.kvl({"36": row(row=36, pr=23)})
        for apply in (False, True):
            rc, out, err = self.run_tool(k, [pr(23, "row-36"), pr(24, "row-36")], apply=apply)
            self.assertEqual((rc, err), (0, ""), apply)
            self.assertEqual(out[1:], ["PR 23: row 36 already linked (one of PR 23, PR 24)"], apply)
        self.assertEqual((k.bucket.updates, k.bucket.row("36")["pr"]), ([], 23))

    def test_three_and_four_named_prs_any_held_one_is_already_linked(self):      # AP2: 3 cases (held first, middle, last), 3 listed lines, 0 writes, rc 0
        cases = [([23, 24, 25], 23), ([23, 24, 25, 26], 25), ([23, 24, 25, 26], 26)]
        for named, held in cases:
            k = fk.kvl({"36": row(row=36, pr=held)})
            rc, out, err = self.run_tool(k, [pr(n, "row-36") for n in named], apply=True)
            self.assertEqual((rc, err, k.bucket.updates, k.bucket.row("36")["pr"]), (0, "", [], held), (named, held))
            self.assertEqual(out[1:], ["PR %d: row 36 already linked (one of %s)" % (held, ", ".join("PR %d" % n for n in named))], (named, held))

    def test_a_row_holding_an_unnamed_pr_is_fatal(self):      # AP3: rc 2, a line naming the row, the held PR and the named PRs, 0 writes
        k = fk.kvl({"36": row(row=36, pr=5), "40": row(row=40)})
        rc, out, err = self.run_tool(k, [pr(23, "row-36"), pr(24, "row-36"), pr(25, "row-40"), pr(5, "row-99")], apply=True)      # row 2339 (R4): PR 5 is now in the feed, titled for another row: case (b), still fatal
        self.assertEqual((rc, k.bucket.row("36")["pr"], k.bucket.row("40")["pr"]), (0, 5, 25))      # row 2400: row 36 is skipped, the clean row 40 links
        self.assertTrue(fatal_line(err, "row 36", "PR 5", "PR 23", "PR 24"), err)
        self.assertIn("the row holds PR 5, not one of the PRs that name it", err)

    def test_a_row_holding_no_pr_and_named_twice_is_fatal_as_before(self):      # pin of AP4 on the new code: rc 2, the K merged PRs name it line, 0 writes
        k = fk.kvl({"36": row(row=36)})
        rc, out, err = self.run_tool(k, [pr(23, "row-36"), pr(24, "row-36")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(fatal_line(err, "row 36", "PR 23", "PR 24"), err)
        self.assertIn("2 merged PRs name it", err)

    def test_one_fatal_row_still_stops_every_write(self):      # AP6: 1 already-linked multi row + 1 row holding an unnamed PR + 1 clean single row: rc 2, 0 writes
        k = fk.kvl({"36": row(row=36, pr=23), "37": row(row=37, pr=9), "40": row(row=40)})
        prs = [pr(23, "row-36"), pr(24, "row-36"), pr(26, "row-37"), pr(27, "row-37"), pr(25, "row-40"), pr(9, "row-98")]      # row 2339 (R4): PR 9 is now in the feed, titled for another row: case (b)
        for apply in (False, True):
            rc, out, err = self.run_tool(k, prs, apply=apply)
            self.assertEqual((rc, k.bucket.row("40")["pr"]), (0, 25 if apply else None), apply)      # row 2400: row 37 is skipped, the clean row 40 links (dry: planned only)
            self.assertTrue(fatal_line(err, "row 37", "PR 9"), err)
            self.assertTrue(any("already linked" in l for l in out), out)      # row 2400: was assertFalse (a refused run printed no link line); now the run goes on and row 36 prints its already-linked line

    def test_the_window_check_stays_first(self):      # Romanoff WO-M68870: row 36 holds PR 23 and names 23, 24, 25, but PR 24 merged before the window: rc 2, 0 writes, no already-linked line
        old = dict(pr(24, "row-36"), merged_at=t96._iso(40 * 86400))
        k = fk.kvl({"36": row(row=36, pr=23)})
        rc, out, err = self.run_tool(k, [pr(23, "row-36"), old, pr(25, "row-36")], apply=True)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("36")["pr"]), (2, [], 23))
        self.assertTrue(fatal_line(err, "row 36"), err)
        self.assertFalse(any("already linked" in l for l in out), out)

    def test_a_multi_pr_row_outside_stage_2_to_4_is_listed_not_fatal(self):      # AP8: stage 5 and stage 1: 1 listed NOT CHECKED line each, rc 0, 0 writes
        for stage in (5, 1):
            k = fk.kvl({"36": row(row=36, pr=23, stage=stage)})
            rc, out, err = self.run_tool(k, [pr(23, "row-36"), pr(24, "row-36")], apply=True)
            self.assertEqual((rc, k.bucket.updates), (0, []), (stage, err))
            self.assertEqual(out[1:], ["NOT CHECKED: PR 23: row 36 is not at stage 2 to 4 in the KV"], stage)

    def test_the_docstring_states_the_new_rule(self):      # AP9: the tool docstring no longer says two merged PRs on one row is always rc 2, and states the new rule
        doc = inspect.getdoc(t96.tool())
        self.assertNotIn("two merged PRs on one row (pr_link", doc)
        self.assertIn("already linked (one of PR a, PR b)", doc)
        self.assertIn("the window check comes first", doc)


if __name__ == "__main__":
    unittest.main()
