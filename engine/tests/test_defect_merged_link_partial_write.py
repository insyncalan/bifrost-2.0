"""Row 2400 (Bifrost Defect): the merged-PR linker (tools/pr_link_merged.py) wrote nothing for ANY row when ONE merged PR was ambiguous (a title naming two rows, a row named by 2+ merged PRs, a title/body mismatch),
so the clean merged rows 2389 2390 2391 2393 2394 never got their pr. Now a fatal case is NOT CHECKED for THOSE rows only, every other row still links in the same run, and the exit code follows what was written:
rc 0 with 1+ link written (or planned, in a dry run) and the rest skipped, rc 2 with none written and 1+ skipped. A feed that is not a feed (entries without a number, contradictory merged fields) still stops the run.
Fixtures only: a fake KV and fake PR lists; no network, no live KV."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kvfake_merge as fk  # noqa: E402
from test_defect_2196 import Base, pr, row  # noqa: E402

TWO_ROWS = "Row 2358 and Row 2366: two things in one"


def nc(out, err):
    return [x for x in out + err.splitlines() if x.startswith("NOT CHECKED")]


class Partial(Base):
    def rows(self, *ts, **k):
        return {t: row(row=int(t), **k) for t in ts}

    def test_a_fatal_row_does_not_stop_the_clean_links(self):      # AP1
        k = fk.kvl(self.rows("9001", "9002"))
        prs = [pr(901, "row-9001", "Row 9001: a"), pr(902, "row-9002", "Row 9002: b"), pr(903, "x", TWO_ROWS)]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual([x for x in out if x.startswith("LINKED")], ["LINKED row 9001 -> PR 901", "LINKED row 9002 -> PR 902"], (out, err))
        self.assertEqual(len([x for x in nc(out, err) if "PR 903" in x]), 1, (out, err))
        self.assertEqual(rc, 0, (out, err))

    def test_exit_code_follows_what_was_written(self):      # AP2
        k = fk.kvl(self.rows("9001"))
        rc, out, err = self.run_tool(k, [pr(901, "row-9001", "Row 9001: a"), pr(903, "x", TWO_ROWS)], apply=True)
        self.assertEqual(rc, 0, (out, err))      # 1 written, 1 skipped: rc 0, the line is printed
        self.assertEqual(len([x for x in nc(out, err) if "PR 903" in x]), 1, (out, err))
        k = fk.kvl(self.rows("9001"))
        rc, out, err = self.run_tool(k, [pr(903, "x", TWO_ROWS)], apply=True)
        self.assertEqual(rc, 2, (out, err))      # 0 written, 1 skipped: rc 2
        self.assertEqual(len([x for x in nc(out, err) if "PR 903" in x]), 1, (out, err))
        k = fk.kvl(self.rows("9001"))
        rc, out, err = self.run_tool(k, [pr(901, "row-9001", "Row 9001: a"), pr(903, "x", TWO_ROWS)], apply=False)
        self.assertEqual((rc, [x for x in out if x.startswith("WOULD LINK")]), (0, ["WOULD LINK row 9001 -> PR 901"]), (out, err))      # dry: a planned link counts

    def test_ambiguous_rows_are_listed_and_never_written(self):      # AP3
        k = fk.kvl(self.rows("9001", "9007"))
        prs = [pr(901, "row-9001", "Row 9001: a"), pr(903, "x", TWO_ROWS), pr(907, "x", "Row 9007: first"), pr(908, "x", "Row 9007: second")]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual([x for x in out if x.startswith("LINKED")], ["LINKED row 9001 -> PR 901"], (out, err))
        lines = nc(out, err)
        self.assertEqual((len([x for x in lines if "PR 903" in x]), len([x for x in lines if "row 9007" in x])), (1, 1), lines)
        self.assertIsNone(k.bucket.row("9007").get("pr"), "an ambiguous row is never written, never guessed")
        self.assertEqual(rc, 0, (out, err))

    def test_the_logged_feed_links_rows_2389_to_2394(self):      # AP4: the live feed as logged: 5 clean PRs beside the ambiguous ones of the cron log
        rows = self.rows("2389", "2390", "2391", "2393", "2394", "2358", "2366", "1879", "2336")
        prs = [pr(1403, "x", "Row 2389: a"), pr(1407, "x", "Row 2390: b"), pr(1406, "x", "Row 2391: c"), pr(1405, "x", "Row 2393: d"), pr(1409, "x", "Row 2394: e"),
               pr(1369, "x", "Row 2358 and Row 2366: two"), pr(1299, "x", "Row 1879: a"), pr(1301, "x", "Row 1879: b")]
        prs += [pr(1322 + i, "x", "Row 2336: part %d" % i) for i in range(8)]
        rc, out, err = self.run_tool(fk.kvl(rows), prs, apply=False)
        self.assertEqual(sorted(x for x in out if x.startswith("WOULD LINK")), sorted("WOULD LINK row %s -> PR %d" % (t, n) for t, n in (("2389", 1403), ("2390", 1407), ("2391", 1406), ("2393", 1405), ("2394", 1409))), (out, err))
        self.assertEqual(rc, 0, (out, err))
        lines = nc(out, err)
        self.assertTrue(any("PR 1369" in x for x in lines) and any("row 1879" in x for x in lines) and any("row 2336" in x for x in lines), lines)

    def test_a_pinned_row_is_still_refused(self):
        k = fk.kvl(dict(self.rows("9001"), **{"9002": row(row=9002, pin="yes")}))
        rc, out, err = self.run_tool(k, [pr(901, "row-9001", "Row 9001: a"), pr(902, "row-9002", "Row 9002: b")], apply=True)
        self.assertEqual([x for x in out if x.startswith("LINKED")], ["LINKED row 9001 -> PR 901"], (out, err))
        self.assertIsNone(k.bucket.row("9002").get("pr"))
        self.assertEqual(rc, 2, (out, err))      # unchanged: a refused planned link is rc 2

    def test_a_broken_feed_still_stops_the_run(self):
        k = fk.kvl(self.rows("9001"))
        rc, out, err = self.run_tool(k, [pr(901, "row-9001", "Row 9001: a"), {"title": "no number"}], apply=True)
        self.assertEqual(([x for x in out if x.startswith("LINKED")], rc), ([], 2), (out, err))


if __name__ == "__main__":
    unittest.main()
