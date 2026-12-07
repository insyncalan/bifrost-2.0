"""Row 2196 (Bifrost 2.0 defect): a merged row-N PR leaves its KV row at stage 2 with pr null, so merge_tick finds nothing.
tools/pr_link_merged.py reads a PR list (open and merged), links each MERGED PR to the row its head branch row-N names, through pr_set.kv_writer (the guard); dry by default; fail closed (rc 2, nothing written).
Fixtures only: a fake KV bucket and fake PR lists; no network, no live KV. APs claimed: AP1 to AP6."""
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
    import pr_link_merged
    return pr_link_merged


def row(**k):
    return dict(dict(row=5, stage=2, stage_numbering=2, title="t", owner="o", pr=None), **k)


def pr(n, ref=None, title="x", state="MERGED"):
    return {"number": n, "title": title, "state": state, "head": {"ref": ref or "main"}}


class Base(unittest.TestCase):
    def run_tool(self, kvl, prs, apply=False):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--prs", "/nonexistent/prs.json"] + (["--apply"] if apply else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tool().main(argv, kvl=kvl, prs=prs)
        return rc, out.getvalue().splitlines(), err.getvalue()


class Link(Base):
    def test_a_merged_row_pr_links_its_row_and_dry_writes_nothing(self):      # AP1: 1 merged PR, stage 2/3/4 linked under --apply, 0 writes in dry
        rows = {"9001": row(row=9001), "9003": row(row=9003, stage=3), "9004": row(row=9004, stage=4)}
        k = fk.kvl(rows)
        prs = [pr(901, "row-9001", "Row 9001: a"), pr(903, "row-9003"), pr(904, "row-9004", "no number here")]
        rc, out, err = self.run_tool(k, prs)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out, ["WOULD LINK row 9001 -> PR 901", "WOULD LINK row 9003 -> PR 903", "WOULD LINK row 9004 -> PR 904"])
        self.assertEqual((k.bucket.updates, [k.bucket.row(t)["pr"] for t in rows]), ([], [None, None, None]))
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual([k.bucket.row(t)["pr"] for t in rows], [901, 903, 904])
        self.assertEqual(len(k.bucket.updates), 3)
        self.assertIn("LINKED row 9001 -> PR 901", out)
        self.assertEqual(k.bucket.row("9001")["stage"], 2)      # linked, not moved

    def test_loose_branch_names_do_not_link(self):      # AP2: 4 shapes, 0 links; the exact branch links (control)
        for ref in ("row-12\n", " row-12", "ROW-12", "row-012"):
            k = fk.kvl({"12": row(row=12), "012": row(row=12)})
            rc, out, err = self.run_tool(k, [pr(7, ref)], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("12")["pr"]), (0, [], None), repr(ref))
            self.assertIn("PR 7: not linked: no row-N head branch", out, repr(ref))
        k = fk.kvl({"12": row(row=12)})
        self.run_tool(k, [pr(7, "row-12")], apply=True)
        self.assertEqual(k.bucket.row("12")["pr"], 7)

    def test_clashes_and_disagreements_are_refused(self):      # AP3: 3 cases (+1 two merged PRs on one row), each rc 2, a NOT CHECKED line naming row and PR, 0 writes
        cases = {
            "two rows": ([pr(20, "row-31", "Row 31 and Row 32: x")], {"31": row(row=31), "32": row(row=32)}, ("PR 20", "row 31")),
            "other pr": ([pr(21, "row-33")], {"33": row(row=33, pr=5)}, ("PR 21", "row 33")),
            "title disagrees": ([pr(22, "row-34", "Row 35: y")], {"34": row(row=34), "35": row(row=35)}, ("PR 22", "row 34")),
            "two prs one row": ([pr(23, "row-36"), pr(24, "row-36")], {"36": row(row=36)}, ("PR 23", "PR 24", "row 36")),
        }
        for name, (prs, rows, words) in cases.items():
            ok = {"40": row(row=40)}
            k = fk.kvl(dict(rows, **ok))
            rc, out, err = self.run_tool(k, prs + [pr(25, "row-40")], apply=True)
            self.assertEqual(rc, 2, name)
            self.assertEqual(k.bucket.updates, [], name)      # the clean row 40 is not written either
            self.assertTrue(any(l.startswith("NOT CHECKED") and all(w in l for w in words) for l in err.splitlines()), (name, err))
            self.assertEqual(k.bucket.row("40")["pr"], None, name)

    def test_an_unreadable_list_is_not_checked_and_unmerged_is_not_linked(self):      # AP4: 3 bad lists rc 2; 2 not-merged PRs 0 links
        for bad in (None, {"number": 4}, [pr(1, "row-5"), "x"]):
            k = fk.kvl({"5": row()})
            rc, out, err = self.run_tool(k, bad, apply=True)
            self.assertEqual(rc, 2, repr(bad))
            self.assertIn("NOT CHECKED", err)
            self.assertEqual((k.bucket.updates, k.bucket.row("5")["pr"]), ([], None))
        k = fk.kvl({"5": row(), "6": row(row=6)})
        rc, out, err = self.run_tool(k, [pr(1, "row-5", state="OPEN"), pr(2, "row-6", state="CLOSED")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []), err)
        self.assertEqual([x for x in out if "not merged" in x], ["PR 1: not linked: not merged", "PR 2: not linked: not merged"])
        # a real file that is not json is the same rc 2
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            with open(path, "w") as f:
                f.write("{not json")
            e = io.StringIO()
            with contextlib.redirect_stderr(e):
                rc = tool().main(["--prs", path, "--apply"], kvl=fk.kvl({"5": row()}))
        self.assertEqual(rc, 2)

    def test_a_rerun_is_a_noop_and_other_stages_are_not_linked(self):      # AP5: 1 re-run 0 writes; stages 0, 1, 5, 6 not linked and NOT CHECKED
        k = fk.kvl({"5": row()})
        self.run_tool(k, [pr(1, "row-5")], apply=True)
        n = len(k.bucket.updates)
        rc, out, err = self.run_tool(k, [pr(1, "row-5")], apply=True)
        self.assertEqual((rc, len(k.bucket.updates), k.bucket.row("5")["pr"]), (0, n, 1), err)
        self.assertIn("PR 1: row 5 already linked", out)
        self.assertFalse(any(x.startswith("LINKED") for x in out), out)
        rows = {str(9500 + s): row(row=9500 + s, stage=s) for s in (0, 1, 5, 6)}
        k = fk.kvl(rows)
        rc, out, err = self.run_tool(k, [pr(800 + s, "row-%d" % (9500 + s)) for s in (0, 1, 5, 6)], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []), err)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED") and "stage 2 to 4" in x]), 4, out)
        self.assertTrue(all(k.bucket.row(t)["pr"] is None for t in rows))

    def test_the_linker_writes_only_through_the_guard(self):      # AP6: 1 tool, 0 direct writes, 0 moves
        import inspect
        src = inspect.getsource(tool())
        for banned in (".update(", ".put(", ".create(", ".delete(", "bucket", "guard.write", "stage="):
            self.assertNotIn(banned, src.split('"""', 2)[2], banned)
        self.assertIn("pr_set.kv_writer", src)
        k = fk.kvl({"5": row(), "6": row(row=6, stage=3)})
        before = {t: k.bucket.row(t)["stage"] for t in ("5", "6")}
        calls = []
        real = k.guard.write

        async def spy(*a, **kw):
            calls.append((a[1], kw.get("by")))
            return await real(*a, **kw)
        k.guard.write = spy
        self.run_tool(k, [pr(1, "row-5"), pr(2, "row-6")], apply=True)
        self.assertEqual(sorted(calls), [("5", "pr-link-merged"), ("6", "pr-link-merged")])
        self.assertEqual({t: k.bucket.row(t)["stage"] for t in ("5", "6")}, before)
        self.assertEqual(len(k.bucket.updates), 2)


if __name__ == "__main__":
    unittest.main()
