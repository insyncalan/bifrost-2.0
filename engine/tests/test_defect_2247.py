"""Row 2247: ONE shared reader of the Row N of a PR title (tools/row_title.py), imported by the linker (tools/pr_link_merged.py, row 2196) and the mover (tools/merged_to_5.py, row 2198).
AP1 one parser, the strict rule; AP2 the titles table; AP3 linker and mover agree on every title, no second title regex in either file; AP4 titles that already worked still work; AP5 a bad title is NOT CHECKED and nothing links or moves.
AP5 of the ticket's file list is the PR body (no git-diff test). LIMIT: the body-row rule of the linker is not touched here; 'Row 0' is read as row 0 by the parser, the linker still refuses a leading zero (its own _valid) and no row 0 exists for the mover.
Fixtures are those of test_defect_2196 (linker) and test_defect_2198 (mover): fake KV, temp files, no live KV, GitHub or Dum-E."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import row_title  # noqa: E402
import merged_to_5 as m5  # noqa: E402
import pr_link_merged  # noqa: E402
import test_defect_2196 as t96  # noqa: E402
import test_defect_2198 as t98  # noqa: E402

READ = ["Row 5: x", "Row 5 x", "Row 5", "Row 0: x"]
REFUSED = [" Row 5: x", "row 5: x", "Row  5: x", "Row\t5: x", "Row\n5: x", "Row 01: x", "Row 1 and 2: x", "Row 5.", "Row 5)"]
BAD = [None, 5, ["Row 5: x"], b"Row 5: x", "Row 5: " + "x" * 300, "Row 5: x\ny", "Row 5: x\x00", "Row 5: x\r"]


def linker(title, rows=("5",)):
    """the linker on one merged PR with this title -> the PR number the row 5 holds after --apply (None = not linked), rc, output"""
    k = t96.fk.kvl({r: t96.row(row=int(r)) for r in rows})
    b = t96.Base("run_tool")
    rc, out, err = b.run_tool(k, [t96.pr(1, "feature/x", title)], apply=True)
    return k, rc, out, err


def mover(title, ticket="5"):
    f = t98.feed_of({"7": t98.rec()})
    e = f["prs"][0]
    e["title"], e["head"] = title, {"ref": "feature/x", "sha": t98.HEAD}
    k = t98.guarded({ticket: t98.krow_ck(row=int(ticket))})
    rc, out = t98.run_tool(k, None, "--apply", reads=t98.APPROVE, obj=f)
    return k, rc, out


class Defect2247(unittest.TestCase):
    def test_one_parser_with_the_strict_rule(self):      # AP1
        self.assertEqual(row_title.title_row("Row 12: x"), ("12", None))
        n, why = row_title.title_row("row 12: x")
        self.assertEqual((n, why), (None, row_title.NO_START))
        self.assertIs(m5.title_row, row_title.title_row)      # the mover uses the shared function itself
        self.assertIs(pr_link_merged.row_title, row_title)      # and so does the linker (imported, not copied)

    def test_the_strict_titles_table(self):      # AP2
        for t in READ:
            n, why = row_title.title_row(t)
            self.assertEqual((n, why), (t.split()[1].rstrip(":"), None), t)
        for t in REFUSED:
            n, why = row_title.title_row(t)
            self.assertIsNone(n, t)
            self.assertTrue(why, t)      # NOT CHECKED with a reason
        self.assertEqual(len(READ), 4)
        self.assertEqual(len(REFUSED), 9)

    def test_the_linker_and_the_mover_agree_on_every_title(self):      # AP3
        for t in READ[:3] + REFUSED:
            want, _ = row_title.title_row(t)
            k, rc, out, err = linker(t)
            kl, rcm, outm = mover(t)
            linked = k.bucket.row("5")["pr"] == 1
            moved = kl.bucket.row("5")["stage"] == 5
            self.assertEqual((linked, moved), (want == "5", want == "5"), (t, out, outm))
        for mod in (pr_link_merged, m5):      # no second regex for the Row N of a title remains in either file
            for name in ("TITLE_MORE", "ROW_ANY", "_ROW_LEAD", "_SECOND", "_CTRL"):
                self.assertFalse(hasattr(mod, name), (mod.__name__, name))
        self.assertEqual(pr_link_merged.ROW_START.pattern.count("row"), 1)      # the one left reads the BODY (its title use is gone)
        kl, rcm, outm = mover("Row 0: x", ticket="5")      # row 0 is named but no row 0 exists: the mover moves nothing
        self.assertEqual(kl.bucket.row("5")["stage"], 2, outm)

    def test_defect_2196_and_2198_titles_that_worked_still_work(self):      # AP4
        for t, n in (("Row 12: x", "12"), ("Row 1626 part B2", "1626"), ("Row 2122: x", "2122"), ("Row 9001 no number here", "9001")):
            k, rc, out, err = linker(t, rows=(n,))
            self.assertEqual((rc, k.bucket.row(n)["pr"]), (0, 1), (t, out, err))
            kl, rcm, outm = mover(t, ticket=n)
            self.assertEqual((rcm, kl.bucket.row(n)["stage"]), (0, 5), (t, outm))

    def test_a_bad_title_is_not_checked_and_nothing_moves(self):      # AP5
        self.assertEqual(len(BAD), 8)
        for t in BAD:
            n, why = row_title.title_row(t)
            self.assertEqual(n, None, repr(t))
            self.assertTrue(why, repr(t))
            if isinstance(t, bytes):
                continue      # bytes cannot be in a json feed: the parser alone says NOT CHECKED above
            k, rc, out, err = linker(t)
            self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None), (repr(t), out, err))
            kl, rcm, outm = mover(t)
            self.assertEqual((kl.bucket.updates, kl.bucket.row("5")["stage"]), ([], 2), (repr(t), outm))


    def test_a_second_row_after_a_hash_is_two_rows_for_both_callers(self):      # Hawkeye CHANGES e50ab3a8: 'Row 5 and #6' named row 5 only
        for t in ("Row 5 and #6", "Row 5 & #6", "Row 5 / #6", "Row 5 or #6", "Row 5 + #6", "Row 5, #6", "Row 5 - #6"):
            n, why = row_title.title_row(t)
            self.assertIsNone(n, t)
            self.assertIn(why, (row_title.TWO_ROWS, row_title.NO_START), t)      # the mover keeps its row-2198 wording for a non-strict lead ('Row 5, #6')
            self.assertEqual(row_title.read(t)[1], row_title.TWO, t)
            k, rc, out, err = linker(t)
            self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"], rc), ([], None, 2), (t, out, err))
            kl, rcm, outm = mover(t)
            self.assertEqual((kl.bucket.updates, kl.bucket.row("5")["stage"]), ([], 2), (t, outm))

if __name__ == "__main__":
    unittest.main()
