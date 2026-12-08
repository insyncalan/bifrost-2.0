"""Row 2218: daily_cut takes as base the newest published tag of any version line (numeric order, no draft, no prerelease), not only v1.3.N.
Stub reader with the release.list / commit.get / commit.list / pr.list / pr.diff shapes of test_w9_4a_daily_cut_reads.py. No GitHub read, no real cut."""
import builtins
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tower"))
import daily_cut as dc  # noqa: E402

L, C1, C2, C3, C4 = (("%x" % n).ljust(40, "0") for n in (0xa1, 0xb2, 0xc3, 0xd4, 0xe5))
SINCE = "2026-12-05T20:00:00Z"
GREEN = [("Tests", "success"), ("Scan", "success")]
WRITE_OPS = ("batch", "git.ref.create", "release.create", "release.publish", "pr.merge", "ledger.write")


def rel(*pairs):
    return {"complete": True, "count": len(pairs), "releases": [{"tag_name": n, "draft": d} for n, d in pairs]}


def pr(n, sha):
    return {"number": n, "title": "PR %d" % n, "state": "closed", "merge_commit_sha": sha, "merged_at": "2026-12-06T09:00:00Z", "updated_at": "2026-12-06T09:%02d:00Z" % (59 - n % 50), "created_at": "2026-12-01T00:00:00Z"}


class Fake:
    def __init__(self, over=None, tag="v1.5.4", tag_sha=L):
        self.calls = []
        runs = [{"id": i, "name": n, "conclusion": c, "status": "completed", "head_sha": s, "created_at": "2026-12-06T08:%02d:00Z" % (59 - i), "event": "push", "head_branch": "main"}
                for i, (s, pairs) in enumerate({C3: GREEN, C2: GREEN, C1: GREEN}.items()) for n, c in pairs]
        self.t = {
            ("release.list", ""): rel(("v1.5.3", False), ("v1.5.4", False), ("v1.5.5", True)),
            ("commit.get", tag): {"ref": tag, "sha": tag_sha, "date": SINCE, "committer_date": SINCE},
            ("commit.list", ""): {"commits": [{"sha": C3}, {"sha": C2}, {"sha": C1}, {"sha": L}], "count": 4, "rows_shown": 4, "complete": True, "truncated": False, "ref": "main"},
            ("run.list", ""): {"runs": runs, "status": "done", "total": 6},
            ("pr.list", ""): {"complete": True, "count": 3, "rows_shown": 3, "prs": [pr(31, C3), pr(30, C2), pr(29, C1)]},
        }
        for n in (29, 30, 31):
            self.t[("pr.diff", str(n))] = {"pr": n, "truncated": False, "file_list": [{"filename": "src/clark/f%d.py" % n}]}
        self.t.update(over or {})

    def read(self, op, target, payload):
        self.calls.append((op, target, payload))
        key = (op, "") if op in ("commit.list", "pr.list", "release.list", "run.list") else (op, target)
        v = self.t.get(key)
        if isinstance(v, Exception):
            raise v
        if v is None:
            raise dc.ReadFailed(op, {"status": "failed", "detail": {"error": "HTTP 422 No commit found for SHA: %s" % target, "kind": "bad_payload"}})
        return v


def snapshot(d):
    out = {}
    for n in sorted(os.listdir(d)):
        with open(os.path.join(d, n)) as fh:
            out[n] = fh.read()
    return out


class Defect2218(unittest.TestCase):
    def run_cut(self, reader, *args, last_cut=None, nosend=True, state=None, expect_exc=False):
        own = state is None
        st = tempfile.mkdtemp() if own else state
        if own or not os.path.exists(os.path.join(st, "train.json")):
            with open(os.path.join(st, "train.json"), "w") as fh:
                json.dump({"line": "1.5", "next_patch": 0}, fh)
        if last_cut:
            with open(os.path.join(st, "last_cut.json"), "w") as fh:
                json.dump(last_cut, fh)
        old = dc.STATE, dc.DUME
        dc.STATE, dc.DUME = st, False
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                dc.cli((["--no-send"] if nosend else []) + ["--cutoff", "2026-12-07T04:00:00Z", *args], reader)
        finally:
            dc.STATE, dc.DUME = old
        self.last_state = st
        return buf.getvalue()

    def test_the_base_is_the_newest_published_tag_by_number(self):
        out = self.run_cut(Fake())
        self.assertIn("last release v1.5.4", out)           # v1.5.5 is a draft: ignored
        self.assertIn("would cut v1.5.5", out)
        self.assertNotIn("no published v1.3.x", out)
        r = Fake({("release.list", ""): rel(("v1.5.9", False), ("v1.5.10", False), ("v1.4.30", False), ("v1.3.99", False), ("v1.5.11", True))}, tag="v1.5.10")
        out = self.run_cut(r)
        self.assertIn("last release v1.5.10", out)           # numeric, not text order
        self.assertIn("would cut v1.5.11", out)
        r = Fake({("release.list", ""): {"complete": True, "count": 3, "releases": [{"tag_name": "v1.5.4", "draft": False}, {"tag_name": "v1.5.6", "draft": False, "prerelease": True}, {"tag_name": "nightly", "draft": False}]}})
        self.assertIn("last release v1.5.4", self.run_cut(r))  # a prerelease and a non-version tag are skipped

    def test_a_dry_run_names_the_rows_merged_since_the_tag(self):
        out = self.run_cut(Fake())
        self.assertIn("DAILY CUT (cut possible)", out)
        self.assertIn("3 merged PRs since v1.5.4; 3 user-visible: #29, #30, #31", out)
        self.assertIn("dry run: nothing created.", out)
        self.assertNotIn("no cut", out.replace("(cut possible)", ""))
        r = Fake({("commit.list", ""): {"commits": [{"sha": L}], "count": 1, "rows_shown": 1, "complete": True, "truncated": False, "ref": "main"},
                  ("pr.list", ""): {"complete": True, "count": 0, "rows_shown": 0, "prs": []}})
        out = self.run_cut(r)
        self.assertIn("(no cut)", out)
        self.assertIn("0 merged PRs since v1.5.4; 0 user-visible", out)
        self.assertIn("no cut now", out)

    def test_an_unreachable_tag_commit_is_not_checked_with_both_shas(self):
        for cl in ([{"sha": C3}, {"sha": C2}, {"sha": C1}], [{"sha": C4}, {"sha": C3}]):   # a branch tag / a squash: the tag commit is not in main
            r = Fake({("commit.list", ""): {"commits": cl, "count": len(cl), "rows_shown": len(cl), "complete": True, "truncated": False, "ref": "main"}})
            out = self.run_cut(r)
            self.assertIn("NOT CHECKED", out)
            self.assertIn(L[:8], out)                       # the tag commit
            self.assertIn(cl[0]["sha"][:8], out)            # the newest main commit it was looked for under
            self.assertIn("(no cut)", out)
            self.assertNotIn("would cut", out)
            self.assertNotIn("0 merged PRs", out)           # never an empty cut as if nothing merged

    def test_a_hostile_release_list_is_not_checked(self):
        hostile = [
            {"complete": False, "count": 40, "releases": [{"tag_name": "v1.5.4", "draft": False}]},          # incomplete
            {"complete": True, "count": 2, "releases": [{"tag_name": 154, "draft": False}, {"tag_name": "v1.5.4", "draft": False}]},   # tag name not a string
            {"complete": True, "count": 2, "releases": [{"tag_name": "latest", "draft": False}, {"tag_name": "v1.x", "draft": False}]},  # no tag is a version
            {"complete": True, "count": 1, "releases": "v1.5.4"},                                           # not a list
        ]
        for rl in hostile:
            r = Fake({("release.list", ""): rl})
            out = self.run_cut(r)
            self.assertIn("NOT CHECKED", out, rl)
            self.assertIn("(no cut)", out)
            self.assertNotIn("would cut", out)
            self.assertNotIn("Traceback", out)
            self.assertEqual(os.listdir(self.last_state), ["train.json"])     # no cut file, no last_cut.json
        # a published tag with no commit behind it
        r = Fake({("commit.get", "v1.5.4"): {"ref": "v1.5.4"}})
        out = self.run_cut(r)
        self.assertIn("NOT CHECKED", out)
        self.assertNotIn("would cut", out)

    def test_dry_writes_nothing_and_a_failed_write_keeps_old_state(self):
        r = Fake()
        self.run_cut(r)
        self.assertEqual(os.listdir(self.last_state), ["train.json"])
        self.assertEqual([c for c in r.calls if c[0] in WRITE_OPS or c[0] == "git.ref.create"], [])
        # a failed write of the report (the log line): no traceback, state folder content unchanged
        st = tempfile.mkdtemp()
        with open(os.path.join(st, "train.json"), "w") as fh:
            json.dump({"line": "1.5", "next_patch": 0}, fh)
        before = snapshot(st)
        real = builtins.open

        def bad(p, mode="r", *a, **k):
            if "daily_cut.log" in str(p) and any(m in mode for m in "aw"):
                raise OSError("disk full")
            return real(p, mode, *a, **k)
        builtins.open = bad
        sent = []
        real_run, real_exists = dc.subprocess.run, os.path.exists
        dc.subprocess.run = lambda *a, **k: sent.append(a)   # READ 2218: never run wo.py send from a test
        try:
            out = self.run_cut(Fake(), nosend=False, state=st)
        finally:
            builtins.open = real
            dc.subprocess.run = real_run
        self.assertEqual(sent, [] if not real_exists(os.path.expanduser("~/wo/pipeline/wo.py")) else sent)
        self.assertIn("would cut v1.5.5", out)
        self.assertEqual(snapshot(st), before)

    def test_a_release_without_a_draft_key_is_not_checked(self):
        # READ 2218: {'tag_name': 'v1.5.4'} with no draft key must not count as published
        for bad in ({"tag_name": "v1.5.9"}, {"tag_name": "v1.5.9", "draft": "false"}, {"tag_name": "v1.5.9", "draft": None}):
            r = Fake({("release.list", ""): {"complete": True, "count": 2, "releases": [{"tag_name": "v1.5.4", "draft": False}, bad]}})
            out = self.run_cut(r)
            self.assertIn("NOT CHECKED", out)
            self.assertNotIn("would cut", out)
            self.assertEqual([c for c in r.calls if c[0] == "commit.get"], [])

    def test_a_non_ascii_digit_or_leading_zero_tag_is_not_a_version(self):
        # READ 2218: v1.<Arabic-Indic 5>.4 and v1.05.4 must not become v1.5.4
        for tag in ("v1.\u0665.4", "v1.05.4", "v01.5.4"):
            r = Fake({("release.list", ""): {"complete": True, "count": 1, "releases": [{"tag_name": tag, "draft": False}]}})
            out = self.run_cut(r)
            self.assertIn("NOT CHECKED", out, tag)
            self.assertNotIn("would cut", out, tag)
            self.assertEqual([c for c in r.calls if c[0] == "commit.get"], [], tag)

    def test_the_unpublished_cut_override_still_wins(self):
        t = Fake({("commit.get", C1): {"ref": C1, "sha": C1, "date": "2026-12-06T06:00:00Z", "committer_date": "2026-12-06T06:00:00Z"}})
        out = self.run_cut(t, last_cut={"sha": C1, "version": "1.5.5"})
        self.assertIn("last release v1.5.5", out)
        self.assertIn("base from state/last_cut.json", out)
        self.assertIn("would cut v1.5.6", out)
        out = self.run_cut(Fake(), last_cut={"sha": C1, "version": "1.5.4"})   # not newer than the published tag: release.list wins
        self.assertIn("base from release.list", out)


if __name__ == "__main__":
    unittest.main()
