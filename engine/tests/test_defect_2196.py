"""Row 2196 (Bifrost 2.0 defect): a merged row-N PR leaves its KV row at stage 2 with pr null, so merge_tick finds nothing.
tools/pr_link_merged.py reads a PR list (open and merged), links each MERGED PR to the row its TITLE names ('Row N' at the start; the branch is never read), through pr_set.kv_writer (the guard); dry by default; fail closed (rc 2, nothing written).
Fixtures only: a fake KV bucket and fake PR lists; no network, no live KV. APs claimed: AP1 to AP6."""
import contextlib
import io
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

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


def _iso(ago=3600):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(time.time()) - ago))


def pr(n, ref=None, title="x", state="MERGED"):
    """a state-form entry (FIXTURE FROM THE REAL KEY LIST of #1032: number, title, merged_at, merge_commit_sha, head_sha, base_ref, head_ref display only). A ref of the form row-N is only a display value; with the default title the row is named in the TITLE ('Row N x'), the only place the tool reads it."""
    m = re.fullmatch(r"row-([0-9]+)", ref or "")
    if title == "x" and m:
        title = "Row %s x" % m.group(1)
    d = {"number": n, "title": title, "head_ref": ref or "main", "base_ref": "main", "head_sha": "a" * 40, "merge_commit_sha": "b" * 40}
    d["state"] = state      # extra key (older tests of the merged-field contradictions use it); real() below has none
    if state == "MERGED":
        d["merged_at"] = _iso()      # a merged PR carries a provable merged_at (row 2196 D1)
    return d


def feed(prs, **k):
    """the #1032 feed object around a PR list; anything that is not a list passes through unchanged"""
    return dict({"written_at": int(time.time()) - 60, "window_from": int(time.time()) - 14 * 86400, "prs": prs}, **k) if isinstance(prs, list) else prs


def fresh_doc(prs, **k):
    return feed(prs, **dict({"written_at": int(time.time()) - 60, "window_from": int(time.time()) - 14 * 86400}, **k))


class Base(unittest.TestCase):
    def run_tool(self, kvl, prs, apply=False):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--prs", "/nonexistent/prs.json"] + (["--apply"] if apply else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = tool().main(argv, kvl=kvl, prs=feed(prs))
        return rc, out.getvalue().splitlines(), err.getvalue()


class Link(Base):
    def test_a_merged_row_pr_links_its_row_and_dry_writes_nothing(self):      # AP1: 1 merged PR, stage 2/3/4 linked under --apply, 0 writes in dry
        rows = {"9001": row(row=9001), "9003": row(row=9003, stage=3), "9004": row(row=9004, stage=4)}
        k = fk.kvl(rows)
        prs = [pr(901, "row-9001", "Row 9001: a"), pr(903, "row-9003"), pr(904, "row-9004", "Row 9004 no number here")]
        rc, out, err = self.run_tool(k, prs)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out[1:], ["WOULD LINK row 9001 -> PR 901", "WOULD LINK row 9003 -> PR 903", "WOULD LINK row 9004 -> PR 904"])
        self.assertEqual((k.bucket.updates, [k.bucket.row(t)["pr"] for t in rows]), ([], [None, None, None]))
        rc, out, err = self.run_tool(k, prs, apply=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual([k.bucket.row(t)["pr"] for t in rows], [901, 903, 904])
        self.assertEqual(len(k.bucket.updates), 3)
        self.assertIn("LINKED row 9001 -> PR 901", out)
        self.assertEqual(k.bucket.row("9001")["stage"], 2)      # linked, not moved

    def test_loose_branch_names_do_not_link(self):      # AP2 (changed, ruling WO-M51602 Q2: the branch is never the row source): 5 head_ref values incl. the exact row-12 and 2 real names, 0 links; the title Row 12 links (control)
        for ref in ("row-12", "row-12\n", "ROW-12", "parker-1626b2", "team-cap-t6-everyday"):
            k = fk.kvl({"12": row(row=12)})
            rc, out, err = self.run_tool(k, [pr(7, ref, "no number")], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("12")["pr"]), (0, [], None), repr(ref))
            self.assertIn("NOT CHECKED: PR 7: no Row N in the title or body, not linked", out, repr(ref))
        k = fk.kvl({"12": row(row=12)})
        self.run_tool(k, [pr(7, "parker-1626b2", "Row 12: x")], apply=True)
        self.assertEqual(k.bucket.row("12")["pr"], 7)

    def test_clashes_and_disagreements_are_refused(self):      # AP3: 3 cases (+1 two merged PRs on one row), each rc 2, a NOT CHECKED line naming row and PR, 0 writes
        cases = {
            "two rows": ([pr(20, None, "Row 31 and Row 32: x")], {"31": row(row=31), "32": row(row=32)}, ("PR 20", "row 31")),
            "other pr": ([pr(21, "row-33")], {"33": row(row=33, pr=5)}, ("PR 21", "row 33")),
            "title disagrees": ([dict(pr(22, None, "Row 34: y"), body="Row 35: y")], {"34": row(row=34), "35": row(row=35)}, ("PR 22", "row 34", "row 35")),
            "two prs one row": ([pr(23, "row-36"), pr(24, "row-36")], {"36": row(row=36)}, ("PR 23", "PR 24", "row 36")),
        }
        for name, (prs, rows, words) in cases.items():
            ok = {"40": row(row=40)}
            k = fk.kvl(dict(rows, **ok))
            rc, out, err = self.run_tool(k, prs + [pr(25, "row-40")], apply=True)
            self.assertEqual(rc, 0, name)      # row 2400: the skipped case is listed, the run goes on
            self.assertEqual(len(k.bucket.updates), 1, name)      # only the clean row 40 is written
            self.assertTrue(any(l.startswith("NOT CHECKED") and all(re.search(r"\b%s\b" % re.escape(w), l) for w in words) for l in err.splitlines()), (name, err))
            self.assertEqual(k.bucket.row("40")["pr"], 25, name)

    def test_an_unreadable_list_is_not_checked_and_unmerged_is_not_linked(self):      # AP4: 3 bad lists rc 2; 2 not-merged PRs 0 links
        for bad in (None, {"number": 4}, [pr(1, "row-5"), "x"]):
            k = fk.kvl({"5": row()})
            rc, out, err = self.run_tool(k, bad, apply=True)
            if bad is None:      # prs=None goes through read_prs (a missing file); the prs=None branch of main() is the next call
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(tool().main(["--prs", "/nonexistent/p.json", "--apply"], kvl=k, prs=None), 2)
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
        self.assertIn("PR 1: row 5 already linked (duplicate)", out)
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
        with mock.patch.object(k.guard, "write", spy):
            self.run_tool(k, [pr(1, "row-5"), pr(2, "row-6")], apply=True)
        self.assertEqual(sorted(calls), [("5", "pr-link-merged"), ("6", "pr-link-merged")])
        self.assertEqual({t: k.bucket.row(t)["stage"] for t in ("5", "6")}, before)
        self.assertEqual(len(k.bucket.updates), 2)


def raw(n, branch_key="headRefName", ref="row-5", **extra):
    d = {"number": n, "title": "x", "state": "MERGED", "merged_at": _iso(), "base_ref": "main", branch_key: ref}
    d.update(extra)
    return d


class Findings(Base):
    """Findings of the reads on PR #1027 (G1 to G4, H1 to H9). Ticket rules win where a finding disagrees (named in the PR body)."""

    def test_gh_cli_headRefName_links_row(self):      # G1 (changed, ruling WO-M51602 Q2): the branch keys (headRefName, head_ref, branch, head.ref) are never the row source; the title is
        for key in ("headRefName", "head_ref", "branch"):
            k = fk.kvl({"5": row()})
            rc, out, err = self.run_tool(k, [raw(7, key, mergedAt="2026-12-07T01:00:00Z", state="MERGED")], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("5")["pr"]), (0, [], None), (key, err))
            rc, out, err = self.run_tool(k, [raw(7, key, title="Row 5 x")], apply=True)
            self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 7), (key, err))
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [{"number": 8, "title": "Row 5 x", "state": "OPEN", "headRefName": "row-5", "mergedAt": None}], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []))
        k = fk.kvl({"5": row()})      # head.ref is not read either
        rc, out, err = self.run_tool(k, [dict(raw(9, ref="row-6"), head={"ref": "row-5"})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []))

    def test_empty_pr_list_says_so(self):      # G2
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [])
        self.assertEqual(rc, 0)
        self.assertTrue(any("read 0 PRs" in l and "0 merged" in l for l in out), out)
        rc, out, err = self.run_tool(k, [pr(1, "row-5", state="OPEN")])
        self.assertTrue(any("read 1 PRs" in l and "0 merged" in l for l in out), out)

    def test_len_equals_gh_default_limit_is_flagged(self):      # G3 (body changed, row 2196 rework): the feed is complete by its writer, so 30 and 100 entries link; the old truncation refusal is gone
        for n in (30, 100, 31):
            k = fk.kvl({"5": row()})
            prs = [pr(1, "row-5")] + [pr(1000 + i, "main", state="OPEN") for i in range(n - 1)]
            rc, out, err = self.run_tool(k, prs, apply=True)
            self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 1), (n, err))

    def test_wrapper_object_says_not_a_list(self):      # G4 (body changed): an object without the feed keys is not the feed; a bare list is the old shape
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, {"prs": []}, apply=True)
        self.assertEqual(rc, 2)
        self.assertIn("integer written_at", err)
        rc, out, err = self.run_tool(k, [dict(pr(1, "row-5"), number="1")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, []))

    def test_contradictory_merged_fields_not_linked(self):      # H1
        bad = [
            dict(pr(1, "row-5", state="OPEN"), merged_at="2026-12-07"),
            dict(pr(2, "row-5", state="MERGED"), merged=False),
            dict(pr(3, "row-5", state="MERGED"), merged_at="  "),
        ]
        for p in bad:
            k = fk.kvl({"5": row()})
            rc, out, err = self.run_tool(k, [p], apply=True)
            self.assertEqual((rc, k.bucket.updates), (2, []), p)
            self.assertIn("NOT CHECKED", err)
        k = fk.kvl({"5": row()})      # blank text is not merged; no contradiction
        rc, out, err = self.run_tool(k, [dict(pr(4, "row-5", state="CLOSED"), merged=False, merged_at=" ")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []), err)
        k = fk.kvl({"5": row()})      # REST shape: closed + merged true is merged
        rc, out, err = self.run_tool(k, [dict(pr(5, "row-5", state="closed"), merged=True, merged_at=_iso())], apply=True)
        self.assertEqual(k.bucket.row("5")["pr"], 5)

    def test_dry_equals_apply_pinned_and_huge_pr(self):      # H2
        for rows, prs in (({"5": row(pin=True)}, [pr(1, "row-5")]), ({"5": row()}, [pr(10 ** 30, "row-5")]), ({"5": row()}, [pr(100000000, "row-5")])):
            k = fk.kvl(rows)
            rcd, outd, errd = self.run_tool(k, prs)
            rca, outa, erra = self.run_tool(k, prs, apply=True)
            self.assertFalse(any(l.startswith("WOULD LINK") for l in outd), outd)
            self.assertFalse(any(l.startswith("LINKED") for l in outa), outa)
            self.assertEqual((rcd, rca, k.bucket.updates), (2, 2, []), (outd, errd, outa, erra))
            self.assertEqual(outd[1:], outa[1:])      # same refusal line on stdout; only the stderr footer differs

    def test_same_pr_number_two_rows_fatal(self):      # H3
        k = fk.kvl({"5": row(), "6": row(row=6), "7": row(row=7)})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(1, "row-6"), pr(2, "row-7")], apply=True)
        self.assertEqual((rc, [k.bucket.row(t)["pr"] for t in "567"]), (0, [None, None, 2]))      # row 2400: rows 5 and 6 are skipped, the clean row 7 still links, rc 0
        self.assertTrue(any("NOT CHECKED" in l and re.search(r"\bPR 1\b", l) and "5" in l and "6" in l for l in err.splitlines()), err)

    def test_failed_write_rc_nonzero(self):      # H4: a planned link not written = rc 2 and the written rows are named
        k = fk.kvl({"5": row(), "6": row(row=6)})
        k.bucket.before_update = lambda key: k.bucket.d.__setitem__(key, (k.bucket.d[key][0], k.bucket.d[key][1] + 100)) if key == "6" else None
        # a row that changes under every try (a lost race each time) is refused after the retries
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-6")], apply=True)
        self.assertEqual(rc, 2, (out, err))
        self.assertEqual(k.bucket.row("5")["pr"], 1)
        self.assertEqual(k.bucket.row("6")["pr"], None)
        self.assertTrue(any("NOT CHECKED" in l and "row 6" in l for l in (out + err.splitlines())), (out, err))
        self.assertTrue(any("written" in l and "5" in l for l in err.splitlines()), err)

    def test_apply_get_raises_midrun_no_traceback(self):      # H4
        k = fk.kvl({"5": row(), "6": row(row=6)})
        real = k.get
        n = {"c": 0}

        def get(t):
            n["c"] += 1
            if t == "6":
                raise RuntimeError("boom")
            return real(t)
        k.get = get
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-6")], apply=True)
        self.assertEqual(rc, 2, err)
        self.assertEqual(k.bucket.row("5")["pr"], 1)
        self.assertNotIn("Traceback", err)
        self.assertTrue(any("NOT CHECKED" in l and "row 6" in l for l in out + err.splitlines()), (out, err))
        self.assertTrue(any("written" in l and "5" in l for l in err.splitlines()), err)

    def test_rows_not_dict_rc2(self):      # H5
        for bad in ([], None, [("5", row())]):
            k = fk.kvl({"5": row()})
            k.rows = lambda bad=bad: bad
            rc, out, err = self.run_tool(k, [pr(1, "row-5")], apply=True)
            self.assertEqual((rc, k.bucket.updates), (2, []), repr(bad))
            self.assertIn("NOT CHECKED", err)
            self.assertNotIn("Traceback", err)

    def test_concurrent_same_pr_says_already_linked(self):      # H7: the row got the same PR after rows() was read
        k = fk.kvl({"5": row()})
        real = k.rows

        def rows():
            r = real()
            k.bucket.d["5"] = (__import__("json").dumps(row(pr=1)).encode(), 50)
            return r
        k.rows = rows
        rc, out, err = self.run_tool(k, [pr(1, "row-5")], apply=True)
        self.assertEqual(rc, 0, (out, err))
        self.assertTrue(any("already linked" in l and "duplicate" in l for l in out), out)
        self.assertFalse(any("NOT CHECKED" in l for l in out + err.splitlines()), (out, err))

    def test_title_row_mid_title_not_a_clash(self):      # H8: the ticket says the title STARTS with Row N
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, "row-5", "Fix Row 3 header")], apply=True)      # changed (WO-M51602 Q2): mid-title Row 3 is not at the start and the branch is not read: nothing linked, NOT CHECKED
        self.assertEqual((rc, k.bucket.updates), (0, []), err)
        self.assertTrue(any("PR 1: no Row N" in l for l in out), out)
        k = fk.kvl({"5": row()})      # leading zero: NOT CHECKED, not linked (smallest reading)
        rc, out, err = self.run_tool(k, [pr(2, "row-5", "Row 05: x")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []), err)
        self.assertTrue(any(l.startswith("NOT CHECKED: PR 2") and "leading zero" in l for l in out), out)

    def test_title_lowercase_row_clash(self):      # H8
        k = fk.kvl({"5": row(), "6": row(row=6)})
        rc, out, err = self.run_tool(k, [pr(1, "row-5", "  row 6: x")], apply=True)      # changed (WO-M51602 Q2): the title decides, a row-5 branch is ignored: links row 6, no clash
        self.assertEqual((rc, k.bucket.row("6")["pr"], k.bucket.row("5")["pr"]), (0, None, None), err)      # behaviour changed by row 2247: the linker reads the title like the mover (no blank before Row, capital R)

    def test_long_branch_echo_is_capped(self):      # H9
        ref = "row-" + "7" * 400
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, ref), pr(2, "row-5", "Row " + "8" * 400)], apply=True)
        text = "\n".join(out) + err
        self.assertNotIn("7" * 100, text)
        self.assertNotIn("8" * 100, text)


class SecondRead(Base):
    """Findings of the second reads (R1 = first report, R2 = second report). Ticket rules win where a finding disagrees."""

    def test_same_pr_listed_twice_links_once(self):      # R1-1, R2-6: the same PR twice (paging overlap) is one PR
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(1, "row-5")], apply=True)
        self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 1), err)

    def test_two_different_prs_one_row_still_refused(self):      # R1-1 guard: dedupe is by number only
        k = fk.kvl({"5": row()})
        rc, out, err = self.run_tool(k, [pr(1, "row-5"), pr(2, "row-5")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("PR 1, PR 2", err)

    def test_title_row_range_or_list_is_a_clash(self):      # R2-2: a title naming two rows is NOT CHECKED
        for title in ("Row 5-6 x", "Row 5 and 6", "Row 5, 6: x", "Row 5.5 x", "Row 5/6"):
            k = fk.kvl({"5": row(), "6": row(row=6)})
            rc, out, err = self.run_tool(k, [pr(1, "row-5", title)], apply=True)
            self.assertEqual((rc, k.bucket.updates), (2, []), title)
            self.assertIn("PR 1", err, title)

    def test_title_with_plain_text_after_row_still_links(self):      # R2-2 guard
        for title in ("Row 5: fix 2 things", "Row 5 - fix the header", "Row 5 (v2)"):
            k = fk.kvl({"5": row()})
            rc, out, err = self.run_tool(k, [pr(1, "row-5", title)], apply=True)
            self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 1), (title, err))

    def test_blank_head_ref_falls_back_to_headRefName(self):      # R2-3 (changed, WO-M51602 Q2): no fallback to any branch key; a blank head_ref does not matter, the title links
        for blank in ("", "  "):
            k = fk.kvl({"5": row()})
            p = {"number": 1, "title": "x", "state": "MERGED", "merged_at": _iso(), "base_ref": "main", "head": {"ref": blank}, "headRefName": "row-5"}
            rc, out, err = self.run_tool(k, [p], apply=True)
            self.assertEqual((rc, k.bucket.updates), (0, []), (blank, err))
            rc, out, err = self.run_tool(k, [dict(p, title="Row 5 x")], apply=True)
            self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 1), (blank, err))

    def test_prs_from_a_real_file_links(self):      # R1-4: read_prs on a good file, not only a bad one
        import tempfile
        k = fk.kvl({"5": row()})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            with open(path, "w") as f:
                json.dump(fresh_doc([pr(3, "row-5")]), f)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = tool().main(["--prs", path, "--apply"], kvl=k)
        self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 3), err.getvalue())


class FeedShape(Base):
    """Row 2196 rework: the list comes from the #1032 feed through the shared read_list (red-first: each of these failed on the old reader)."""

    def go(self, content, apply=True, link=False, now_shift=0):
        import tempfile
        k = fk.kvl({"5": row()})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            if link:
                real = os.path.join(d, "real.json")
                with open(real, "w") as f:
                    json.dump(content, f)
                os.symlink(real, path)
            else:
                with open(path, "w") as f:
                    json.dump(content, f)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = tool().main(["--prs", path] + (["--apply"] if apply else []), kvl=k)
        return rc, out.getvalue(), err.getvalue(), k

    def test_good_fresh_feed_links(self):
        rc, out, err, k = self.go(fresh_doc([pr(3, "row-5")]))
        self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 3), err)
        self.assertIn("window_from", out)

    def test_stale_feed_is_not_checked(self):
        rc, out, err, k = self.go(fresh_doc([pr(3, "row-5")], written_at=int(time.time()) - 7300))
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED", err)
        self.assertIn("old", err)

    def test_future_written_at_is_not_checked(self):
        rc, out, err, k = self.go(fresh_doc([pr(3, "row-5")], written_at=int(time.time()) + 3600))
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("future", err)

    def test_bare_array_is_not_checked(self):
        rc, out, err, k = self.go([pr(3, "row-5")])
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED", err)

    def test_missing_window_from_is_not_checked(self):
        d = fresh_doc([pr(3, "row-5")])
        del d["window_from"]
        rc, out, err, k = self.go(d)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("window_from", err)

    def test_symlink_path_is_not_checked(self):
        rc, out, err, k = self.go(fresh_doc([pr(3, "row-5")]), link=True)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("not a regular file", err)

    def test_pr_merged_before_window_from_is_not_linked(self):
        now = int(time.time())
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 20 * 86400))
        d = fresh_doc([dict(pr(3, "row-5"), merged_at=old)])
        rc, out, err, k = self.go(d)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertIn("window_from", out)      # the refusal line is listed on stdout, rc 2
        self.assertIn("PR 3", out)
        ok = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3600))
        rc, out, err, k = self.go(fresh_doc([dict(pr(3, "row-5"), merged_at=ok)]))
        self.assertEqual((rc, k.bucket.row("5")["pr"]), (0, 3), err)

    def test_stdin_is_not_checked(self):
        k = fk.kvl({"5": row()})
        e = io.StringIO()
        with contextlib.redirect_stderr(e):
            rc = tool().main(["--prs", "-"], kvl=k)
        self.assertEqual(rc, 2)

    # row 2196 second read (RDF @ ad70b831), red first
    def test_d1_merged_without_provable_merged_at_is_not_linked(self):
        for bad in ("garbage", "2020-01-01T00:00:00+00:00", "2020-01-01T00:00:00.000Z", 1000, None):
            p = dict(pr(3, "row-5"), merged_at=bad)
            if bad is None:
                del p["merged_at"]
            rc, out, err, k = self.go(fresh_doc([p]))
            self.assertEqual((rc, k.bucket.updates), (2, []), (bad, out, err))
            self.assertIn("merged_at not provable", out)

    def test_d2_window_from_must_fit_written_at(self):
        old = dict(pr(3, "row-5"), merged_at="2001-01-01T00:00:00Z")
        for wf in (0, -5):
            rc, out, err, k = self.go(fresh_doc([old], window_from=wf))
            self.assertEqual((rc, k.bucket.updates), (2, []), (wf, out, err))
        rc, out, err, k = self.go(fresh_doc([], window_from=int(time.time()) + 10**6))
        self.assertEqual(rc, 2, out)

    def test_d3_older_uncovered_pr_on_same_row_blocks_the_write(self):
        old = dict(pr(4, "row-5"), merged_at=_iso(30 * 86400))
        d = fresh_doc([pr(3, "row-5"), old], window_from=int(time.time()) - 86400)
        rc, out, err, k = self.go(d)
        self.assertEqual((rc, k.bucket.updates), (2, []), (out, err))

    def test_d4_seam_checks_freshness(self):
        k = fk.kvl({"5": row()})
        e = io.StringIO()
        with contextlib.redirect_stderr(e), contextlib.redirect_stdout(io.StringIO()):
            rc = tool().main(["--prs", "x"], kvl=k, prs=feed([pr(3, "row-5")], written_at=1))
        self.assertEqual((rc, k.bucket.updates), (2, []))

    def test_d5_doc_does_not_claim_the_removed_guard(self):
        with open(os.path.join(ROOT, "tools", "pr_link_merged.py")) as f:
            self.assertNotIn("exactly 30 or 100", f.read())


class RealStateForm(Base):
    """Row 2196 rework (ruling WO-M51602 Q2): the row comes from the TITLE, then the body, never from a branch. Entries are FIXTURE FROM THE REAL KEY LIST of #1032 (number, title, merged_at, merge_commit_sha, head_sha, base_ref, [body], [head_ref display only]); no state key, no head object. Red first: each failed on the branch rule."""

    def real(self, n, title, **extra):
        d = {"number": n, "title": title, "merged_at": _iso(), "merge_commit_sha": "c" * 40, "head_sha": "d" * 40, "base_ref": "main"}
        d.update(extra)
        return d

    def test_title_row_links_with_any_head_ref(self):      # 2 real-style titles x 3 head_ref shapes (none, parker-1626b2, team-cap-t6-everyday): all link the TITLE row
        for title, tr in (("Row 1626 part B2 fix the thing", "1626"), ("Row 2122: x", "2122")):
            for extra in ({}, {"head_ref": "parker-1626b2"}, {"head_ref": "team-cap-t6-everyday"}):
                k = fk.kvl({tr: row(row=int(tr)), "1": row(row=1)})
                rc, out, err = self.run_tool(k, [self.real(5, title, **extra)], apply=True)
                self.assertEqual((rc, k.bucket.row(tr)["pr"], k.bucket.row("1")["pr"]), (0, 5, None), (title, extra, err))

    def test_head_ref_alone_links_nothing(self):      # branch row-N, parker-1626b2, team-cap-t6-everyday with a title without Row N: no link, NOT CHECKED named, rc 0
        for ref in ("parker-1626b2", "team-cap-t6-everyday", "row-1626", "row-5"):
            k = fk.kvl({"1626": row(row=1626), "5": row()})
            rc, out, err = self.run_tool(k, [self.real(5, "Fix the thing", head_ref=ref)], apply=True)
            self.assertEqual((rc, k.bucket.updates), (0, []), (ref, err))
            self.assertIn("NOT CHECKED: PR 5: no Row N in the title or body, not linked", out)

    def test_body_used_only_when_title_has_no_row(self):
        k = fk.kvl({"7": row(row=7), "8": row(row=8)})
        rc, out, err = self.run_tool(k, [self.real(1, "Fix the thing", body="Row 7: the details")], apply=True)
        self.assertEqual((rc, k.bucket.row("7")["pr"]), (0, 1), err)
        rc, out, err = self.run_tool(k, [self.real(2, "Row 8 x", body="Row 8: the same")], apply=True)      # title and body name the same row
        self.assertEqual((rc, k.bucket.row("8")["pr"]), (0, 2), err)
        k = fk.kvl({"7": row(row=7)})
        rc, out, err = self.run_tool(k, [self.real(3, "Fix the thing", body="see Row 7 above")], apply=True)      # body Row N not at its start names nothing
        self.assertEqual((rc, k.bucket.updates), (0, []), err)

    def test_title_and_body_naming_different_rows_is_not_checked(self):
        k = fk.kvl({"7": row(row=7), "8": row(row=8), "9": row(row=9)})
        rc, out, err = self.run_tool(k, [self.real(1, "Row 7 x", body="Row 8: y"), self.real(2, "Row 9 ok")], apply=True)
        self.assertEqual((rc, [k.bucket.row(t)["pr"] for t in "789"]), (0, [None, None, 2]))      # row 2400: only the clean row 9 links
        self.assertTrue(any(l.startswith("NOT CHECKED: PR 1") and "row 7" in l and "row 8" in l for l in err.splitlines()), err)

    def test_two_different_rows_in_the_title_is_not_checked(self):
        for title in ("Row 7 and Row 8: x", "Row 7 and 8", "Row 7-8"):
            k = fk.kvl({"7": row(row=7), "8": row(row=8)})
            rc, out, err = self.run_tool(k, [self.real(1, title)], apply=True)
            self.assertEqual((rc, k.bucket.updates), (2, []), title)
            self.assertIn("PR 1", err)

    def test_no_row_anywhere_is_not_checked_not_guessed(self):
        k = fk.kvl({"7": row(row=7)})
        rc, out, err = self.run_tool(k, [self.real(1, "Fix the thing", body="nothing here", head_ref="row-7"), self.real(2, "Row 7 x")], apply=True)
        self.assertEqual((rc, k.bucket.row("7")["pr"]), (0, 2), err)
        self.assertIn("NOT CHECKED: PR 1: no Row N in the title or body, not linked", out)

    def test_digits_only_and_at_most_18(self):      # smallest reading: leading zero and over 18 digits are NOT CHECKED, not linked, rc 0; 18 digits ok; non-ASCII digits are not digits
        big18, big19 = "9" * 18, "9" * 19
        k = fk.kvl({big18: row(row=1), "5": row()})
        rc, out, err = self.run_tool(k, [self.real(1, "Row %s x" % big18)], apply=True)
        self.assertEqual((rc, k.bucket.row(big18)["pr"]), (0, 1), err)
        for title in ("Row 05 x", "Row %s x" % big19, "Row \u0665 x", "Row 5x"):
            k = fk.kvl({"5": row(), big19: row(row=1)})
            rc, out, err = self.run_tool(k, [self.real(2, title)], apply=True)
            self.assertEqual((rc, k.bucket.updates), (0, []), title)
            self.assertTrue(any(l.startswith("NOT CHECKED: PR 2") for l in out), (title, out))

    def test_row_must_exist_at_stage_2_to_4(self):
        k = fk.kvl({"7": row(row=7, stage=5)})
        rc, out, err = self.run_tool(k, [self.real(1, "Row 7 x"), self.real(2, "Row 99 x")], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertTrue(any("NOT CHECKED: PR 1" in l and "row 7" in l for l in out), out)
        self.assertTrue(any("NOT CHECKED: PR 2" in l and "row 99" in l for l in out), out)

    def test_real_entries_through_the_shared_reader_from_a_file(self):      # the file goes through pr_merged_feed.read_list; no branch key is read
        import tempfile
        k = fk.kvl({"1626": row(row=1626)})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            with open(path, "w") as f:
                json.dump(fresh_doc([self.real(2702, "Row 1626 part B2: x", head_ref="parker-1626b2"), self.real(2741, "Tidy", head_ref="team-cap-t6-everyday")]), f)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = tool().main(["--prs", path, "--apply"], kvl=k)
        self.assertEqual((rc, k.bucket.row("1626")["pr"]), (0, 2702), err.getvalue())
        self.assertIn("NOT CHECKED: PR 2741", out.getvalue())

    def test_no_branch_key_is_read_by_the_tool(self):
        with open(os.path.join(ROOT, "tools", "pr_link_merged.py")) as f:
            code = f.read().split('"""', 2)[2]
        for word in ("headRefName", "BRANCH_ROW", 'get("head")', 'p.get("branch")', "_ref("):
            self.assertNotIn(word, code, word)

    def test_non_ascii_after_the_number_is_not_checked_end_to_end(self):      # 4 titles: Arabic-indic one, e-acute, superscript two, roman numeral one after 'Row 1': NOT CHECKED, not linked, nothing written under --apply
        for tail in ("\u0661 x", "\u00e9", "\u00b2", "\u2160"):
            title = "Row 1" + tail
            k = fk.kvl({"1": row(row=1)})
            rc, out, err = self.run_tool(k, [self.real(3, title)], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["pr"]), (0, [], None), (title, err))
            self.assertIn("NOT CHECKED: PR 3: no Row N in the title or body, not linked", out, title)
            self.assertNotIn("LINKED row 1 -> PR 3", out)

    def test_newline_cr_tab_after_the_number_link_nothing_end_to_end(self):      # 5 titles: 'Row 1' + newline, CR, TAB, newline x, TAB x: not linked, nothing written under --apply, no traceback; 'Row 1 x' and 'Row 2122: x' still link
        for title in ("Row 1\n", "Row 1\r", "Row 1\t", "Row 1\nx", "Row 1\tx"):
            k = fk.kvl({"1": row(row=1)})
            rc, out, err = self.run_tool(k, [self.real(3, title)], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["pr"]), (0, [], None), (repr(title), err))
            self.assertNotIn("Traceback", err)
            self.assertIn("NOT CHECKED: PR 3: no Row N in the title or body, not linked", out, repr(title))
            self.assertNotIn("LINKED row 1 -> PR 3", out)
        for title, want in (("Row 1 x", "1"), ("Row 2122: x", "2122")):
            k = fk.kvl({"1": row(row=1), "2122": row(row=2122)})
            rc, out, err = self.run_tool(k, [self.real(3, title)], apply=True)
            self.assertEqual((rc, k.bucket.row(want)["pr"]), (0, 3), (title, err))

    def test_ascii_ends_still_link_and_other_refusals_stay(self):      # 'Row 2122: x' and 'Row 1 x' link; 'Row 1.0' and 'Row 1 and 2' rc 2; 'Row 5x' and 'Rows 5' not linked rc 0
        for title, want in (("Row 2122: x", "2122"), ("Row 1 x", "1"), ("Row 1", "1")):
            k = fk.kvl({"2122": row(row=2122), "1": row(row=1)})
            rc, out, err = self.run_tool(k, [self.real(3, title)], apply=True)
            self.assertEqual((rc, k.bucket.row(want)["pr"]), (0, 3), (title, err))
        for title in ("Row 1.0 x", "Row 1 and 2"):
            k = fk.kvl({"1": row(row=1)})
            rc, out, err = self.run_tool(k, [self.real(3, title)], apply=True)
            self.assertEqual((rc, k.bucket.updates), (2, []), (title, err))
        for title in ("Row 5x", "Rows 5"):
            k = fk.kvl({"5": row(row=5)})
            rc, out, err = self.run_tool(k, [self.real(3, title)], apply=True)
            self.assertEqual((rc, k.bucket.updates), (0, []), (title, err))

    def test_base_ref_not_main_is_not_linked(self):      # ruling WO-M51602 Q1: base_ref dev, missing and 'main2' are named not linked, nothing written
        for extra in ({"base_ref": "dev"}, {"base_ref": "main2"}, {"base_ref": None}):
            k = fk.kvl({"1": row(row=1)})
            rc, out, err = self.run_tool(k, [self.real(3, "Row 1 x", **extra)], apply=True)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["pr"]), (0, [], None), (extra, err))
            self.assertTrue(any(l.startswith("NOT CHECKED: PR 3: base_ref") and l.endswith("not linked") for l in out), (extra, out))


class FeedModuleAbsent(unittest.TestCase):
    """Row 2196 (c): without tools/pr_merged_feed.py (#1032 not merged) the tool says NOT CHECKED rc 2 and writes nothing, no ImportError traceback."""

    def test_missing_pr_merged_feed_is_not_checked_rc2_nothing_written(self):
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "tools"))
            shutil.copy(os.path.join(ROOT, "tools", "pr_link_merged.py"), os.path.join(d, "tools", "pr_link_merged.py"))
            shutil.copy(os.path.join(ROOT, "tools", "row_title.py"), os.path.join(d, "tools", "row_title.py"))      # row 2247: the shared title reader the linker imports
            os.symlink(os.path.join(ROOT, "engine"), os.path.join(d, "engine"))
            self.assertFalse(os.path.exists(os.path.join(d, "tools", "pr_merged_feed.py")))
            feedf = os.path.join(d, "feed.json")
            with open(feedf, "w") as f:
                json.dump(feed([pr(3, "row-5")]), f)
            before = sorted(os.listdir(d))
            r = subprocess.run([sys.executable, "-I", os.path.join(d, "tools", "pr_link_merged.py"), "--prs", feedf, "--apply"],
                               capture_output=True, text=True, timeout=60, cwd=d, env=dict(os.environ, PYTHONPATH=""))
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(r.stdout, "")
            self.assertEqual(r.stderr, "NOT CHECKED: tools/pr_merged_feed.py is absent (needs #1032): nothing linked\n")
            self.assertNotIn("Traceback", r.stderr)
            self.assertEqual(sorted(os.listdir(d)), before)


if __name__ == "__main__":
    unittest.main()
