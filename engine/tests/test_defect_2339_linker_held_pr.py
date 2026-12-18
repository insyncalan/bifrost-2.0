"""Row 2339: in tools/pr_link_merged.py a row that holds a PR that is NOT one of the 2+ merged PRs that name it is decided by the held PR itself, from the feed only (the tool reads no GitHub; ruling Romanoff WO-M69163, WO-M69178):
(a) the held PR is in the feed and its own title names this row: already linked, one listed line, not fatal;
(b) it is in the feed and its title names another row or none: fatal as before (rc 2, nothing written);
(c) it is not in the feed (older than the window): one listed NOT CHECKED line, not fatal, nothing written for that row.
Unchanged: a row holding one of its named PRs, the window check first, the stage 2 to 4 rule, no held PR = fatal. Fixtures of test_defect_2196 only: a fake KV bucket and fake PR lists; no network, no live KV."""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_defect_2196 as t96  # noqa: E402
from test_defect_2196 import Base, fk, pr, row  # noqa: E402


def fatal_line(err, *words):
    return any(l.startswith("NOT CHECKED") and all(re.search(r"\b%s\b" % re.escape(w), l) for w in words) for l in err.splitlines())


HELD = dict(pr(5, "row-36", "Row 36: the first PR"), base_ref="release")      # in the feed, its own title names row 36, but it is not counted among the PRs that name the row (base_ref is not main), so it is not one of the named PRs


class HeldPr(Base):
    def test_a_held_pr_in_the_feed_naming_the_row_is_linked(self):      # AP1: 1 listed line, 0 fatal, 0 writes, dry and --apply
        k = fk.kvl({"36": row(row=36, pr=5)})
        prs = [HELD, pr(23, "row-36"), pr(24, "row-36")]
        for apply in (False, True):
            rc, out, err = self.run_tool(k, prs, apply=apply)
            self.assertEqual((rc, err), (0, ""), apply)
            self.assertEqual([l for l in out if "row 36" in l], ["PR 5: row 36 already linked (holds PR 5, one of PR 23, PR 24)"], out)
        self.assertEqual((k.bucket.updates, k.bucket.row("36")["pr"]), ([], 5))

    def test_a_held_pr_outside_the_feed_is_listed_not_checked_and_not_fatal(self):      # AP2: 1 NOT CHECKED line, 0 fatal, 0 writes for the row (a clean row 40 still links under --apply)
        k = fk.kvl({"36": row(row=36, pr=5), "40": row(row=40)})
        rc, out, err = self.run_tool(k, [pr(23, "row-36"), pr(24, "row-36"), pr(25, "row-40")], apply=True)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual([l for l in out if "row 36" in l], ["NOT CHECKED: row 36 holds PR 5, outside the feed window, its title is not read; nothing written for this row"], out)
        self.assertEqual((k.bucket.row("36")["pr"], k.bucket.row("40")["pr"]), (5, 25))
        self.assertEqual(len(k.bucket.updates), 1)

    def test_a_held_pr_naming_another_row_stays_fatal(self):      # AP3: PR 5 is in the feed, titled Row 99: 1 fatal line, rc 2, 0 writes (also a held PR with no Row N title)
        for title in ("Row 99: other", "no row number here"):
            k = fk.kvl({"36": row(row=36, pr=5), "40": row(row=40)})
            rc, out, err = self.run_tool(k, [pr(5, None, title), pr(23, "row-36"), pr(24, "row-36"), pr(25, "row-40")], apply=True)
            self.assertEqual((rc, k.bucket.row("36")["pr"], k.bucket.row("40")["pr"]), (0, 5, 25), title)      # row 2400: row 36 skipped, row 40 links
            self.assertTrue(fatal_line(err, "row 36", "PR 5", "PR 23", "PR 24"), err)
            self.assertIn("the row holds PR 5, not one of the PRs that name it", err)

    def test_rows_1879_and_2127_as_seen_do_not_stop_the_run(self):      # AP4: held 952 / 1001 are outside the feed, named 1209 1261 1299 1301 / 1228 1296: rc 0, 0 fatal, 2 listed lines for the 2 rows, another row still links
        k = fk.kvl({"1879": row(row=1879, pr=952), "2127": row(row=2127, pr=1001), "2300": row(row=2300)})
        prs = [pr(n, "row-1879") for n in (1209, 1261, 1299, 1301)] + [pr(n, "row-2127") for n in (1228, 1296)] + [pr(1400, "row-2300")]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual((rc, err), (0, ""))
        listed = [l for l in out if l.startswith("NOT CHECKED: row ")]
        self.assertEqual(len(listed), 2, out)
        self.assertTrue(any("row 1879 holds PR 952" in l for l in listed) and any("row 2127 holds PR 1001" in l for l in listed), listed)
        self.assertEqual((k.bucket.row("1879")["pr"], k.bucket.row("2127")["pr"], k.bucket.row("2300")["pr"]), (952, 1001, 1400))

    def test_a_row_holding_one_named_pr_is_still_linked(self):      # AP5 pin (passes before and after): 1 listed line "already linked (one of", 0 fatal
        k = fk.kvl({"36": row(row=36, pr=23)})
        rc, out, err = self.run_tool(k, [pr(23, "row-36"), pr(24, "row-36")], apply=True)
        self.assertEqual((rc, err, k.bucket.updates), (0, "", []))
        self.assertEqual(out[1:], ["PR 23: row 36 already linked (one of PR 23, PR 24)"])

    def test_the_window_check_and_the_stage_rule_still_apply_after_a(self):      # (a) with a PR older than the window among the named: still fatal; (a) with the row at stage 5: listed not-at-stage, not fatal
        old = dict(pr(24, "row-36"), merged_at=t96._iso(40 * 86400))
        k = fk.kvl({"36": row(row=36, pr=5)})
        rc, out, err = self.run_tool(k, [HELD, pr(23, "row-36"), old], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(fatal_line(err, "row 36"), err)
        k = fk.kvl({"36": row(row=36, pr=5, stage=5)})
        rc, out, err = self.run_tool(k, [HELD, pr(23, "row-36"), pr(24, "row-36")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertTrue(any("row 36 is not at stage 2 to 4" in l for l in out), out)
