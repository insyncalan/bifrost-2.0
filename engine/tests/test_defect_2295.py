"""Row 2295: daily_cut takes the merged PRs from the first line of each commit message (commit.list), never from pr.list.
Stub reader in the style of test_defect_2218.py. No GitHub read, no real cut."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tower"))
import daily_cut as dc  # noqa: E402

L, C1, C2, C3 = (("%x" % n).ljust(40, "0") for n in (0xa1, 0xb2, 0xc3, 0xd4))
SINCE = "2026-12-05T20:00:00Z"
GREEN = [("Tests", "success"), ("Scan", "success")]


class Fake:
    def __init__(self, commits, extra=None):
        self.calls = []
        runs = [{"id": i, "name": n, "conclusion": c, "status": "completed", "head_sha": s, "created_at": "2026-12-06T08:%02d:00Z" % (59 - i), "event": "push", "head_branch": "main"}
                for i, (s, pairs) in enumerate({C3: GREEN, C2: GREEN, C1: GREEN}.items()) for n, c in pairs]
        rows = commits + [{"sha": L}]
        self.t = {
            ("release.list", ""): {"complete": True, "count": 1, "releases": [{"tag_name": "v1.5.4", "draft": False}]},
            ("commit.get", "v1.5.4"): {"ref": "v1.5.4", "sha": L, "date": SINCE, "committer_date": SINCE},
            ("commit.list", ""): {"commits": rows, "count": len(rows), "rows_shown": len(rows), "complete": True, "truncated": False, "ref": "main"},
            ("run.list", ""): {"runs": runs, "status": "done", "total": 6},
        }
        self.t.update(extra or {})

    def read(self, op, target, payload):
        self.calls.append((op, target, payload))
        key = (op, "") if op in ("commit.list", "release.list", "run.list") else (op, target)
        v = self.t.get(key)
        if v is None:
            if op == "pr.diff":
                return {"pr": int(target), "truncated": False, "file_list": [{"filename": "src/clark/f%s.py" % target}]}
            raise dc.ReadFailed(op, {"status": "failed", "detail": {"error": "HTTP 422 No commit found for SHA: %s" % target, "kind": "bad_payload"}})
        return v


def cm(sha, message):
    return {"sha": sha, "message": message}


class Defect2295(unittest.TestCase):
    def run_cut(self, reader):
        with tempfile.TemporaryDirectory() as st:
            with open(os.path.join(st, "train.json"), "w") as fh:
                json.dump({"line": "1.5", "next_patch": 0}, fh)
            old = dc.STATE, dc.DUME
            dc.STATE, dc.DUME = st, False
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    dc.cli(["--no-send", "--cutoff", "2026-12-07T04:00:00Z"], reader)
            finally:
                dc.STATE, dc.DUME = old
            return buf.getvalue()

    def test_a_squash_message_gives_its_pr(self):
        self.assertEqual(dc.prs_of_commits([cm(C3, "Row 9: thing (#31)\n\nbody (#99)")], {C3}), {31: "Row 9: thing (#31)"})

    def test_a_merge_commit_message_gives_its_pr(self):
        self.assertEqual(list(dc.prs_of_commits([cm(C3, "Merge pull request #7 from x/row-7\n\nRow 7")], {C3})), [7])

    def test_a_commit_without_a_pr_number_adds_none(self):
        self.assertEqual(dc.prs_of_commits([cm(C3, "Release notes"), {"sha": C2}, cm(C1, "fix (#x)")], {C3, C2, C1}), {})

    def test_a_commit_outside_shas_is_ignored(self):
        self.assertEqual(dc.prs_of_commits([cm(C3, "A (#31)"), cm(C2, "B (#30)")], {C3}), {31: "A (#31)"})

    def test_the_cut_never_calls_pr_list(self):
        r = Fake([cm(C3, "Row 31: t (#31)"), cm(C2, "Row 30: t (#30)"), cm(C1, "Row 29: t (#29)")])
        out = self.run_cut(r)
        self.assertIn("3 merged PRs since v1.5.4; 3 user-visible: #29, #30, #31", out)
        self.assertNotIn("pr.list", {c[0] for c in r.calls})

    def test_the_live_1000_incomplete_pr_list_shape_no_longer_blocks_the_cut(self):
        live = {"complete": False, "count": 1000, "pages": 10, "rows_shown": 300, "prs": []}   # the shape seen live: would have been NOT CHECKED
        r = Fake([cm(C3, "Row 31: t (#31)"), cm(C2, "Row 30: t (#30)"), cm(C1, "Row 29: t (#29)")], {("pr.list", ""): live})
        out = self.run_cut(r)
        self.assertIn("would cut v1.5.5", out)
        self.assertNotIn("NOT CHECKED", out)
        self.assertNotIn("pr.list", {c[0] for c in r.calls})

    def test_a_list_longer_than_300_rows_reaches_back_to_since(self):
        top = [cm(C3, "Row 350: t (#350)"), cm(C2, "Row 349: t (#349)"), cm(C1, "Row 348: t (#348)")]
        rest = [cm(("%x" % (0x10000 + n)).ljust(40, "0"), "Row %d: t (#%d)" % (n, n)) for n in range(347, 0, -1)]
        r = Fake(top + rest)
        self.assertEqual(len(r.t[("commit.list", "")]["commits"]), 351)   # 350 commits after the base plus the base itself
        out = self.run_cut(r)
        self.assertIn("350 merged PRs since v1.5.4; 350 user-visible", out)
        self.assertIn("would cut v1.5.5", out)
        self.assertNotIn("NOT CHECKED", out)
        self.assertNotIn("pr.list", {c[0] for c in r.calls})

    def test_commits_that_name_no_pr_are_counted_and_printed(self):
        r = Fake([cm(C3, "Row 31: t (#31)"), cm(C2, "Release notes"), cm(C1, "Row 29: t (#29)"), cm("e5".ljust(40, "0"), "Bump the lock")])
        out = self.run_cut(r)
        self.assertIn("2 merged PRs since v1.5.4; 2 user-visible: #29, #31", out)   # the cut is not silently smaller: the 2 commits are said
        self.assertIn("2 commits name no PR", out)
        self.assertIn(C2[:8], out)   # AP2: the 8-character short sha of each unnamed commit is printed
        self.assertIn("e5".ljust(40, "0")[:8], out)

    def test_one_commit_that_names_no_pr_is_printed_as_1_commits(self):
        r = Fake([cm(C3, "Row 31: t (#31)"), cm(C2, "Release notes")])
        self.assertIn("1 commits name no PR", self.run_cut(r))

    def nopr(self, n):
        return [cm(("%x" % (0xe0 + i)).ljust(40, "0"), "Bump %d" % i) for i in range(n)]

    def test_more_than_5_commits_without_a_pr_print_5_shas_then_dots(self):
        extra = self.nopr(7)   # newest first: e0 .. e6
        out = self.run_cut(Fake([cm(C3, "Row 31: t (#31)")] + extra))
        want = ", ".join(c["sha"][:8] for c in extra[:5])
        self.assertIn("7 commits name no PR (%s, ...)" % want, out)
        self.assertNotIn(extra[5]["sha"][:8], out)
        self.assertNotIn(extra[6]["sha"][:8], out)

    def test_exactly_5_commits_without_a_pr_print_all_5_and_no_dots(self):
        extra = self.nopr(5)
        out = self.run_cut(Fake([cm(C3, "Row 31: t (#31)")] + extra))
        self.assertIn("5 commits name no PR (%s)" % ", ".join(c["sha"][:8] for c in extra), out)
        self.assertNotIn("...", out)

    def test_one_commit_without_a_pr_prints_its_sha_and_no_dots(self):
        out = self.run_cut(Fake([cm(C3, "Row 31: t (#31)"), cm(C2, "Release notes")]))
        self.assertIn("1 commits name no PR (%s)" % C2[:8], out)
        self.assertNotIn("...", out)

    def test_no_commit_without_a_pr_prints_no_such_text(self):
        out = self.run_cut(Fake([cm(C3, "Row 31: t (#31)")]))
        self.assertNotIn("name no PR", out)

    def test_shas_without_pr_are_8_characters_in_commit_order(self):
        cs = [cm(C3, "A (#1)"), cm(C2, "x"), cm(C1, "y")]
        self.assertEqual(dc.shas_without_pr(cs, {C3, C2, C1}), [C2[:8], C1[:8]])
        self.assertEqual(dc.shas_without_pr(cs, {C1}), [C1[:8]])


if __name__ == "__main__":
    unittest.main()
