"""Row 2141 (Bifrost 2.0 defect): live_gates_run says 'no KV row has this PR' because the KV rows at stage 2 hold pr null. Nothing links an open PR to its row, though pr_set.py (row 2094) can write it.
tools/pr_link.py reads the open PRs (a list of {number, title, head: {ref}}), reads the KV rows and links each open PR to the row its title or branch names, one pr_set write per row; dry by default.
Fixtures only: a fake KV bucket and fake PR lists; no network, no live KV, nothing under ~/wo/state. APs claimed by this file: AP1 to AP5 (see the PR body for the differences from the ticket text)."""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)
import kvfake_merge as fk  # noqa: E402


def tool():
    import pr_link
    return pr_link


def row(**k):
    return dict(dict(row=5, stage=2, stage_numbering=2, title="t", owner="o", pr=None), **k)


def pr(n, ref=None, title="x"):
    return {"number": n, "title": title, "head": {"ref": ref or "main"}}




class Base(unittest.TestCase):
    def run_tool(self, kvl, prs, apply=False, read_prs=None):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--prs", "/nonexistent/prs.json"] + (["--apply"] if apply else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tool().main(argv, kvl=kvl, prs=prs)
        return rc, out.getvalue().splitlines(), err.getvalue()


class Link(Base):
    def test_an_open_row_pr_is_linked_to_its_row(self):      # AP1
        k = fk.kvl({"2123": row(row=2123)})
        rc, out, err = self.run_tool(k, [pr(988, "row-2123")], apply=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(k.bucket.row("2123")["pr"], 988)
        self.assertEqual(len(k.bucket.updates), 1)
        self.assertIn("LINKED row 2123 -> PR 988", out)

    def test_a_title_naming_the_row_links_it_too(self):      # AP1
        k = fk.kvl({"2124": row(row=2124)})
        self.run_tool(k, [pr(7, "feature", "Row 2124: something")], apply=True)
        self.assertEqual(k.bucket.row("2124")["pr"], 7)

    def test_stage_2_rows_with_open_prs_are_linked_and_the_rest_are_not(self):      # AP2: 4 stage-2 rows 2082 2115 2120 2124, one with no open PR, one at stage 0
        rows = {t: row(row=int(t)) for t in ("2082", "2115", "2120", "2124")}
        rows["2000"] = row(row=2000, stage=0)
        k = fk.kvl(rows)
        prs = [pr(10, "row-2082"), pr(11, "row-2115"), pr(12, "row-2120"), pr(13, "row-2000")]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual([k.bucket.row(t)["pr"] for t in ("2082", "2115", "2120", "2124", "2000")], [10, 11, 12, None, None])
        self.assertEqual(len(k.bucket.updates), 3)      # 0 wrong rows: the stage-0 row is not written
        self.assertTrue(any("PR 13" in x and "not linked" in x for x in out), out)

    def test_an_unmatched_pr_is_not_linked_and_is_listed_with_the_reason(self):      # AP3
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(50, "dependabot/x", "Bump y")], apply=True)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))
        self.assertEqual([x for x in out if "PR 50" in x], ["PR 50: not linked: no row in its title or its branch"])

    def test_a_pr_for_a_row_that_has_another_pr_is_refused_and_listed(self):
        k = fk.kvl({"5": row(pr=3)})
        rc, out, err = self.run_tool(k, [pr(9, "row-5")], apply=True)
        self.assertEqual((k.bucket.row("5")["pr"], k.bucket.updates), (3, []))
        self.assertTrue(any("PR 9" in x and "not linked" in x for x in out), out)

    def test_a_dry_run_writes_nothing(self):      # Hawkeye: the dry-run-writes-nothing assertion
        k = fk.kvl({"5": row(), "6": row(row=6)})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-6")])
        self.assertEqual(rc, 0, err)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"], k.bucket.row("6")["pr"]), ([], None, None))
        self.assertEqual([x for x in out if x.startswith("WOULD LINK")], ["WOULD LINK row 5 -> PR 1", "WOULD LINK row 6 -> PR 2"])

    def test_two_open_prs_for_one_row_link_nothing_and_say_so(self):
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-5")], apply=True)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))
        self.assertTrue(any("row 5" in x and "2 open PRs" in x for x in out), out)


class Read(Base):
    def test_live_gates_run_finds_the_linked_row(self):      # AP4: the collector's own lookup, on the rows after the link
        import gh_facts_collect as g
        rows = {"5": row()}
        k = fk.kvl(rows)
        self.assertEqual(g.ticket_for_pr({"5": k.bucket.row("5")}, 88)[1], "PR 88: NOT CHECKED: no KV row has this PR")
        self.run_tool(k, [pr(88, "row-5")], apply=True)
        self.assertEqual(g.ticket_for_pr({"5": k.bucket.row("5")}, 88), ("5", None))

    def test_an_unreadable_pr_state_keeps_pr_null(self):      # AP5: the PR list cannot be read -> pr stays null, one NOT CHECKED line, exit 2, nothing written
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, None, apply=True)
        self.assertEqual(rc, 2)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))
        self.assertIn("NOT CHECKED: the open PRs were not read", err + "\n".join(out))

    def test_a_kv_that_cannot_be_read_is_not_checked_and_nothing_is_written(self):      # AP5
        class Bad:
            def rows(self):
                raise RuntimeError("down")
        rc, out, err = self.run_tool(Bad(), [pr(1, "row-5")], apply=True)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: KV rows not read", err + "\n".join(out))


if __name__ == "__main__":
    unittest.main()
