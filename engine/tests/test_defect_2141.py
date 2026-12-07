"""Row 2141 (Bifrost 2.0 defect): live_gates_run says 'no KV row has this PR' because the KV rows at stage 2 hold pr null. Nothing links an open PR to its row, though pr_set.py (row 2094) can write it.
tools/pr_link.py reads the open PRs (a list of {number, title, head: {ref}}), reads the KV rows and links each open PR to the row its head branch row-N names (the title is not read), one pr_set write per row; dry by default.
Fixtures only: a fake KV bucket and fake PR lists; no network, no live KV, nothing under ~/wo/state. APs claimed by this file: AP1 to AP6 (see the PR body for the differences from the ticket text)."""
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
    def test_an_open_row_pr_is_linked_in_a_supported_stage_only(self):      # AP1: 1 linked in stage 2 (and 3, 4), 0 linked in stage 0, 5, 6
        rows = {"9001": row(row=9001), "9003": row(row=9003, stage=3), "9004": row(row=9004, stage=4), "9000": row(row=9000, stage=0), "9005": row(row=9005, stage=5), "9006": row(row=9006, stage=6)}
        k = fk.kvl(rows)
        prs = [pr(900 + i, "row-90%02d" % i) for i in range(7) if i != 2]
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual({t: k.bucket.row(t)["pr"] for t in rows}, {"9001": 901, "9003": 903, "9004": 904, "9000": None, "9005": None, "9006": None})
        self.assertEqual(len(k.bucket.updates), 3)
        self.assertIn("LINKED row 9001 -> PR 901", out)
        self.assertTrue(any("PR 900" in x and "not at stage 2 to 4" in x for x in out), out)

    def test_the_title_is_not_read_only_the_head_branch_names_a_row(self):
        k = fk.kvl({"9101": row(row=9101)})
        rc, out, err = self.run_tool(k, [pr(7, "feature", "Row 9101: something")], apply=True)
        self.assertEqual((k.bucket.updates, k.bucket.row("9101")["pr"]), ([], None))
        self.assertEqual([x for x in out if "PR 7" in x], ["PR 7: not linked: no row-N head branch"])

    def test_fixture_stage_2_rows_are_linked(self):      # AP2: 3 fixture rows linked, 0 wrong; no real row is named
        rows = {t: row(row=int(t)) for t in ("9201", "9202", "9203", "9204")}
        k = fk.kvl(rows)
        rc, out, err = self.run_tool(k, [pr(21, "row-9201"), pr(22, "row-9202"), pr(23, "row-9203")], apply=True)
        self.assertEqual([k.bucket.row(t)["pr"] for t in rows], [21, 22, 23, None])
        self.assertEqual(len(k.bucket.updates), 3)

    def test_an_unmatched_pr_is_not_linked(self):      # AP3
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(50, "dependabot/x", "Bump y")], apply=True)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))
        self.assertEqual([x for x in out if "PR 50" in x], ["PR 50: not linked: no row-N head branch"])

    def test_a_pr_for_a_row_that_has_another_pr_is_refused_and_listed(self):
        k = fk.kvl({"5": row(pr=3)})
        rc, out, err = self.run_tool(k, [pr(9, "row-5")], apply=True)
        self.assertEqual((k.bucket.row("5")["pr"], k.bucket.updates), (3, []))
        self.assertTrue(any("PR 9" in x and "not linked" in x for x in out), out)

    def test_a_dry_run_writes_nothing(self):      # AP6: a dry run writes nothing
        k = fk.kvl({"5": row(), "6": row(row=6)})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-6")])
        self.assertEqual(rc, 0, err)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"], k.bucket.row("6")["pr"]), ([], None, None))
        self.assertEqual([x for x in out if x.startswith("WOULD LINK")], ["WOULD LINK row 5 -> PR 1", "WOULD LINK row 6 -> PR 2"])

    def test_a_rerun_for_the_same_pr_is_unchanged_not_an_empty_reason(self):
        k = fk.kvl({"5": row(pr=1)})
        rc, out, err = self.run_tool(k, [pr(1, "row-5")], apply=True)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("5")["pr"]), (0, [], 1), err)
        self.assertFalse(any(x.rstrip().endswith("not linked:") for x in out), out)
        self.assertFalse(any(x.startswith("LINKED") for x in out), out)

    def test_the_write_carries_by_pr_link(self):
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, "row-5")], apply=True)
        self.assertEqual(k.bucket.row("5")["pr"], 1)
        e = k.bucket.row("5")["fix_log"][-1]
        self.assertEqual(e["by"], "pr-link")      # cmd in fix_log is fixed to "pr-set" by pr_set.plan

    def test_a_write_that_fails_is_listed_and_not_a_link(self):
        k = fk.kvl({"5": row()})
        k.bucket.update = None      # the store refuses every write
        rc, out, err = self.run_tool(k, [pr(1, "row-5")], apply=True)
        self.assertFalse(any(x.startswith("LINKED") for x in out), out)
        self.assertTrue(any("PR 1: not linked" in x for x in out), out)
        self.assertEqual(k.bucket.row("5")["pr"], None)

    def test_two_open_prs_for_one_row_link_nothing_and_say_so(self):
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-5")], apply=True)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))
        self.assertTrue(any("row 5" in x and "2 open PRs" in x for x in out), out)


class Files(Base):
    def run_file(self, kvl, text, args=()):
        import tempfile
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "prs.json")
            if text is not None:
                with open(path, "w") as f:
                    f.write(text)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = tool().main(["--prs", path] + list(args), kvl=kvl)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def test_a_real_prs_file_is_read_and_a_bad_one_is_not_checked(self):      # AP5: an unreadable list keeps pr null
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_file(k, '[{"number": 4, "head": {"ref": "row-5"}}]', ["--apply"])
        self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 4))
        k = fk.kvl({"5": row()})
        for bad in (None, "{not json", '{"number": 4}', "[]x"):
            rc, out, err = self.run_file(k, bad, ["--apply"])
            self.assertEqual(rc, 2, bad)
            self.assertIn("NOT CHECKED: the open PRs were not read", err)
        self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))

    def test_an_entry_that_is_not_a_pr_is_listed_not_dropped(self):
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [5, {"number": "7", "head": {"ref": "row-5"}}, pr(8, "row-5")], apply=True)
        self.assertEqual(k.bucket.row("5")["pr"], 8)
        self.assertEqual(len([x for x in out if x.startswith("entry ")]), 2)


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
