"""Row 2148 (Bifrost 2.0 defect): the pr_link dry run printed WOULD LINK for rows the apply refuses, `row-12` plus a newline linked row 12, and a bad stage was listed with exit 0.
Fixtures only: a fake KV bucket and fake PR lists; no network, no live KV. APs claimed by this file: AP1 to AP5."""
import contextlib
import io
import os
import re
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


def pr(n, ref):
    return {"number": n, "title": "x", "head": {"ref": ref}}


class Base(unittest.TestCase):
    def run_tool(self, kvl, prs, apply=False):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--prs", "/nonexistent/prs.json"] + (["--apply"] if apply else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tool().main(argv, kvl=kvl, prs=prs)
        return rc, out.getvalue().splitlines(), err.getvalue()


class Defect2148(Base):
    def test_the_dry_run_refuses_what_apply_refuses(self):      # AP1: 3 rows (pr set, pinned, pr x), 3 refusals, 0 WOULD LINK, dry and apply lines agree
        rows = {"7001": row(row=7001, pr=77), "7002": row(row=7002, pin="held"), "7003": row(row=7003, pr="x")}
        prs = [pr(1, "row-7001"), pr(2, "row-7002"), pr(3, "row-7003")]
        for t, n in (("7001", 1), ("7002", 2), ("7003", 3)):
            dry_k, apply_k = fk.kvl({t: rows[t]}), fk.kvl({t: rows[t]})
            rc1, dry, err1 = self.run_tool(dry_k, [pr(n, "row-" + t)])
            rc2, app, err2 = self.run_tool(apply_k, [pr(n, "row-" + t)], apply=True)
            self.assertEqual((rc1, rc2), (0, 0), (err1, err2))
            self.assertFalse(any("WOULD LINK" in x for x in dry), dry)
            self.assertEqual(len(dry), 1, dry)
            self.assertIn("not linked", dry[0])
            self.assertEqual(dry, app)
            self.assertEqual((dry_k.bucket.updates, apply_k.bucket.updates), ([], []))
        k = fk.kvl(rows)
        rc, out, err = self.run_tool(k, prs)
        self.assertEqual(len([x for x in out if "not linked" in x]), 3, out)
        self.assertEqual([x for x in out if x.startswith("WOULD LINK")], [])
        # a row that already has the same pr: the dry run says so, never WOULD LINK
        k = fk.kvl({"5": row(pr=1)})
        rc, dry, err = self.run_tool(k, [pr(1, "row-5")])
        rc2, app, err2 = self.run_tool(fk.kvl({"5": row(pr=1)}), [pr(1, "row-5")], apply=True)
        self.assertEqual(dry, app)
        self.assertEqual(len(dry), 1, dry)
        self.assertIn("already", dry[0])
        self.assertFalse(dry[0].startswith("WOULD LINK"))
        # a row pr_set accepts is still WOULD LINK
        rc, ok, err = self.run_tool(fk.kvl({"6": row(row=6)}), [pr(4, "row-6")])
        self.assertEqual(ok, ["WOULD LINK row 6 -> PR 4"])

    def test_row_12_newline_does_not_link(self):      # AP2: 1 newline name not linked, 2 rows linked
        rows = {"12": row(row=12), "120": row(row=120)}
        k = fk.kvl(rows)
        rc, out, err = self.run_tool(k, [pr(1, "row-12\n")], apply=True)
        self.assertEqual((k.bucket.updates, k.bucket.row("12")["pr"]), ([], None))
        self.assertEqual(out, ["PR 1: not linked: no row-N head branch"])
        k = fk.kvl(rows)
        rc, out, err = self.run_tool(k, [pr(2, "row-12"), pr(3, "row-120")], apply=True)
        self.assertEqual((k.bucket.row("12")["pr"], k.bucket.row("120")["pr"]), (2, 3))
        self.assertEqual(len(k.bucket.updates), 2)

    def test_a_bad_stage_is_not_checked_exit_2(self):      # AP3: 1 row NOT CHECKED, rc 2, nothing written
        for bad in (row(row=8, stage_numbering=None), row(row=8, stage="x"), row(row=8, stage=99)):
            k = fk.kvl({"8": bad, "9": row(row=9)})
            rc, out, err = self.run_tool(k, [pr(1, "row-8"), pr(2, "row-9")], apply=True)
            self.assertEqual(rc, 2, (bad, out, err))
            self.assertIn("NOT CHECKED", err)
            self.assertEqual(k.bucket.updates, [])
            self.assertFalse(any(x.startswith("LINKED") for x in out), out)

    def test_the_four_non_link_names_still_do_not_link(self):      # AP4: 4 names, 0 links, next to the newline name the old match linked
        names = ("row-12.5", "row-12-fix", "Revert row-12", "Row-12", "row-12\n")
        for i, name in enumerate(names):
            k = fk.kvl({"12": row(row=12)})
            rc, out, err = self.run_tool(k, [pr(i + 1, name)], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("12")["pr"]), (0, [], None), name)
            self.assertEqual(out, ["PR %d: not linked: no row-N head branch" % (i + 1)], name)
        k = fk.kvl({"12": row(row=12)})
        rc, out, err = self.run_tool(k, [pr(i + 1, n) for i, n in enumerate(names)])
        self.assertEqual(out, ["PR %d: not linked: no row-N head branch" % (i + 1) for i in range(5)])

    def test_only_ascii_digits_name_a_row(self):      # an Arabic-Indic number is not a row number
        arabic = "row-\u0661\u0662"
        k = fk.kvl({"12": row(row=12)})
        rc, out, err = self.run_tool(k, [pr(1, arabic)], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertEqual(out, ["PR 1: not linked: no row-N head branch"])

    def test_the_fix_adds_no_write_path(self):      # AP5: 0 new write paths; the dry run asks pr_set's own decision, the one write stays pr_set.kv_writer
        with open(os.path.join(ROOT, "tools", "pr_link.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(len(re.findall(r"pr_set\.plan\(", src)), 1)
        self.assertEqual(len(re.findall(r"kv_writer\(", src)), 1)
        self.assertEqual(len(re.findall(r"write\(\{", src)), 1)
        self.assertEqual(len(re.findall(r"\bopen\(", src)), 1)      # read_prs only
        for word in ("guard.write", "subprocess", "urlopen", "requests", "os.system", "kvl.put", "kvl.set"):
            self.assertNotIn(word, src)
        k = fk.kvl({"7": row(row=7, pr=77)})
        self.run_tool(k, [pr(1, "row-7")])
        self.assertEqual(k.bucket.updates, [])


if __name__ == "__main__":
    unittest.main()
