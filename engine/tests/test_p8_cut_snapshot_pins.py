"""P8 cut_snapshot pins: pins for the behaviour of engine/release/cut_snapshot.py: the green rules, the ledger snapshot, the GitHub-read mode and the command exit codes.
Each test name says what is pinned. The ledger path is fed by patching bifrost.merged.rows and the cut_ready reads (the rows and the facts are plain dicts);
the GitHub-read path is fed by a small fake request in the consumer's shapes.
LIMIT: no network, no real Dum-E request, no real ledger file, no real Mergify run."""
import contextlib
import copy
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT / "tower"))
import cut_snapshot as S  # noqa: E402
from bifrost import merged  # noqa: E402

BOT = "mergify[bot]"
REPO = "insyncalan/clark"
OLD = "0" * 40
M = "3a41155846fe1ac2ebdf4aacbedb915fa81c09b9"
TREE = "03dd0c2bd542216194be5d16ec170e3122d90184"
T1, T2 = "1" * 40, "2" * 40
LAST = {"tag": "v1.0.0", "sha": OLD, "date": "2026-11-26T20:00:00+00:00"}
NOW = "2026-11-27T12:00:00+04:00"
QUEUE = {"pr": 2505, "head_sha": T1, "head_ref": "mergify/merge-queue/1", "tree": TREE, "conclusion": "success", "run_url": "u"}


class Fake:
    """a fake request(op, payload, target) in the consumer's shapes."""
    def __init__(self, prs=(), releases=None, tag_commit=None, trees=None, checks=None, merged_by=None, complete=True):
        self.prs, self.merged_by, self.complete = list(prs), merged_by or {}, complete
        self.releases = releases if releases is not None else [{"tag_name": "v1.0.0", "draft": False, "prerelease": False}]
        self.tag_commit = tag_commit if tag_commit is not None else {"sha": OLD, "date": "2026-11-26T20:00:00Z", "committer_date": "2026-11-26T20:00:00Z"}
        self.trees, self.checks, self.asked = trees or {}, checks or {}, []

    def __call__(self, op, payload, target=""):
        self.asked.append((op, payload.get("ref") or payload.get("sha") or target))
        if op == "release.list":
            return {"status": "done", "detail": {"releases": self.releases}}
        if op == "commit.get":
            if payload["ref"] in self.trees:
                return {"status": "done", "detail": {"sha": payload["ref"], "tree": self.trees[payload["ref"]]}}
            return {"status": "done", "detail": dict(self.tag_commit)}
        if op == "pr.list":
            detail = {"prs": copy.deepcopy(self.prs)}
            if self.complete is not None:
                detail["complete"] = self.complete
            return {"status": "done", "detail": detail}
        if op == "pr.get":
            return {"status": "done", "detail": {"pr": {"number": int(target), "merged_by": self.merged_by.get(int(target))}}}
        if op == "commit.checks":
            return {"status": "done", "detail": {"check_runs": self.checks.get(payload["sha"], []), "complete": True}}
        raise AssertionError(op)


def pr(n, at, sha=None, base="main", **kw):
    return dict({"number": n, "title": "t%d" % n, "draft": False, "head_sha": None, "head_ref": "x", "base_ref": base, "merged_at": at,
                 "merge_commit_sha": sha or ("%040x" % n), "user": "owner"}, **kw)


def draft(n, head, **kw):
    return dict({"number": n, "title": "merge queue: merged #2504: x", "draft": True, "head_sha": head, "head_ref": "mergify/merge-queue/1", "user": BOT,
                 "merged_at": None, "merge_commit_sha": None}, **kw)


def ok_check():
    return [{"name": "Tests passed", "status": "completed", "conclusion": "success", "details_url": "run"}]


def lrow(n, at="2026-11-27T08:00:00+00:00", **kw):
    return dict({"pr": n, "row": "r%d" % n, "merge_sha": "%040x" % n, "files": [], "stage": "5", "work": "active", "release": None, "merged_at": at,
                 "merged_by": BOT, "tree": TREE, "queue": dict(QUEUE)}, **kw)


def from_ledger(rows, last=LAST):
    with mock.patch.object(merged, "rows", return_value={str(r["pr"]): r for r in rows}), \
            mock.patch.object(S.cut_ready, "ready_from_ledger", return_value=({}, {})), \
            mock.patch.object(S.cut_ready, "epics_from_ledger", return_value={}):
        return S.snapshot_from_ledger("none.db", last, REPO, now=NOW, live_epics=0)


class GreenRules(unittest.TestCase):
    def test_green_from_facts_neutral_not_green(self):
        self.assertEqual(S.green_from_facts(BOT, TREE, dict(QUEUE))["mergify"], "success")
        for word in ("neutral", "skipped"):
            g = S.green_from_facts(BOT, TREE, dict(QUEUE, conclusion=word))
            self.assertIsNone(g["mergify"], word)
            self.assertIn(word, g["why"])

    def test_green_from_facts_tree_not_hex_not_checked(self):
        g = S.green_from_facts(BOT, TREE, dict(QUEUE, tree="not-a-sha"))
        self.assertIsNone(g["mergify"])
        self.assertTrue(g["why"].startswith("not checked: queue.tree"), g["why"])

    def test_sha40_refuses_41_hex(self):
        self.assertTrue(S._sha40("a" * 40))
        self.assertFalse(S._sha40("a" * 41))
        g = S.green_from_facts(BOT, TREE, dict(QUEUE, tree="a" * 41))
        self.assertTrue(g["why"].startswith("not checked: queue.tree"), g["why"])


class LedgerSnapshot(unittest.TestCase):
    def test_snapshot_from_ledger_pr_n_boundary(self):
        rows = [lrow(i, "2026-11-27T08:00:00+00:00") for i in range(1, S.PR_N + 2)]
        s = from_ledger(rows)
        self.assertEqual(len(s["merges"]), S.PR_N)
        self.assertTrue(any("1 older merges beyond the first %d" % S.PR_N in x for x in s["limits"]), s["limits"])
        s = from_ledger(rows[:S.PR_N])
        self.assertEqual(len(s["merges"]), S.PR_N)
        self.assertFalse(any("older merges" in x for x in s["limits"]), s["limits"])

    def test_snapshot_from_ledger_stage_none_string(self):
        s = from_ledger([lrow(7, stage="None")])
        self.assertEqual(s["merges"][0]["stage"], "unknown")
        self.assertTrue(any("PR 7" in x and "stage unknown" in x for x in s["limits"]), s["limits"])

    def test_snapshot_from_ledger_work_defaults_active(self):
        missing = lrow(7)
        del missing["work"]
        s = from_ledger([missing, lrow(8, work=None), lrow(9, work="hold")])
        self.assertEqual({m["pr"]: m["work"] for m in s["merges"]}, {7: "active", 8: "active", 9: "hold"})

    def test_when_without_offset_is_snapshot_error(self):
        with self.assertRaises(S.SnapshotError):
            from_ledger([lrow(7)], last=dict(LAST, date="2026-11-26T20:00:00"))
        s = from_ledger([lrow(7), lrow(8, at="2026-11-27T08:00:00")])
        self.assertEqual([m["pr"] for m in s["merges"]], [7])
        self.assertTrue(any("PR 8 has no merge time" in x for x in s["limits"]), s["limits"])


class GithubReadSnapshot(unittest.TestCase):
    def snap(self, prs, **kw):
        return S.build_snapshot(Fake(prs=prs, **kw), now=NOW)

    def test_build_snapshot_merged_at_equal_since_excluded(self):
        s = self.snap([pr(5, "2026-11-26T20:00:00Z"), pr(6, "2026-11-26T20:00:01Z")])
        self.assertEqual([m["pr"] for m in s["merges"]], [6])

    def test_build_snapshot_base_ref_not_main_excluded(self):
        s = self.snap([pr(5, "2026-11-27T08:00:00Z", base="release"), pr(6, "2026-11-27T08:00:00Z")])
        self.assertEqual([m["pr"] for m in s["merges"]], [6])

    def test_build_snapshot_unknown_row_name_pr_n(self):
        s = self.snap([pr(77, "2026-11-27T08:00:00Z")])
        self.assertEqual(s["merges"][0]["row"], "pr-77")
        s = S.build_snapshot(Fake(prs=[pr(77, "2026-11-27T08:00:00Z")]), now=NOW, rows={"77": {"row": "1500"}})
        self.assertEqual(s["merges"][0]["row"], "1500")

    def test_build_snapshot_skips_prerelease(self):
        rel = [{"tag_name": "v1.1.0-rc1", "draft": False, "prerelease": True}, {"tag_name": "v1.0.0", "draft": False, "prerelease": False}]
        self.assertEqual(self.snap([], releases=rel)["last_release"]["tag"], "v1.0.0")

    def test_last_release_skips_prerelease(self):
        rel = [{"tag_name": "v1.1.0-rc1", "draft": False, "prerelease": True}, {"tag_name": "v1.0.0", "draft": False, "prerelease": False}]
        last, _ = S.last_release_from_request(Fake(releases=rel))
        self.assertEqual(last["tag"], "v1.0.0")

    def test_last_release_no_date_is_snapshot_error(self):
        with self.assertRaises(S.SnapshotError):
            S.last_release_from_request(Fake(tag_commit={"sha": OLD}))

    def test_list_prs_missing_complete_is_complete(self):
        self.assertEqual(S.list_prs(Fake(complete=None))[1], True)
        self.assertEqual(S.list_prs(Fake(complete=False))[1], False)
        self.assertEqual(self.snap([], complete=None)["limits"], [])

    def test_merged_by_of_empty_is_read_failed(self):
        for by in (None, ""):
            with self.assertRaises(S.ReadFailed):
                S.merged_by_of(Fake(merged_by={4: by}), 4)
        self.assertEqual(S.merged_by_of(Fake(merged_by={4: "owner"}), 4), "owner")


class MergifyGreen(unittest.TestCase):
    def world(self, **kw):
        return Fake(trees={M: TREE, T1: TREE, T2: TREE}, checks={T1: ok_check(), T2: ok_check()}, **kw)

    def green(self, prs):
        return S.mergify_green(self.world(), {"pr": 2504, "merge_sha": M, "merged_by": BOT}, prs, True)

    def test_mergify_green_draft_missing_not_a_draft(self):
        self.assertEqual(self.green([draft(2505, T1)])["mergify"], "success")
        null = draft(2505, T1, draft=None)
        absent = draft(2505, T1)
        del absent["draft"]
        for row in (null, absent):
            g = self.green([row])
            self.assertIsNone(g["mergify"])
            self.assertIn("no Mergify merge-queue draft", g["why"])

    def test_mergify_green_newest_draft_first(self):
        g = self.green([draft(2505, T1), draft(2507, T2)])
        self.assertEqual((g["mergify"], g["draft_pr"], g["tested_sha"]), ("success", 2507, T2))


class Command(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = S.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def steps(self):
        return mock.patch.dict(sys.modules, {"dume_steps": types.SimpleNamespace(dume_request=lambda who: Fake(releases=[]))})

    def test_main_last_flags_need_ledger(self):
        with tempfile.TemporaryDirectory() as d, self.steps():
            out = os.path.join(d, "s.json")
            code, _, err = self.run_main("--out", out, "--last-tag", "v1.0.0")
            self.assertEqual(code, 2)
            self.assertIn("--last-* need --ledger", err)
            self.assertFalse(os.path.exists(out))

    def snap_of(self, greens, nones):
        n = greens + nones
        return {"merges": [{}] * n, "main": [{"mergify": "success"}] * greens + [{"mergify": None}] * nones, "sources": []}

    def test_main_ledger_green_count_in_line(self):
        flags = ["--last-tag", "v1.0.0", "--last-sha", OLD, "--last-date", "2026-11-26T20:00:00+00:00"]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(S, "snapshot_from_ledger", return_value=self.snap_of(2, 1)):
            code, out, _ = self.run_main("--out", os.path.join(d, "s.json"), "--ledger", "x.db", *flags)
        self.assertEqual(code, 0)
        self.assertIn("(3 merges, 2 green)", out)

    def test_main_github_green_count_in_line(self):
        with tempfile.TemporaryDirectory() as d, self.steps(), mock.patch.object(S, "build_snapshot", return_value=self.snap_of(2, 1)):
            code, out, _ = self.run_main("--out", os.path.join(d, "s.json"))
        self.assertEqual(code, 0)
        self.assertIn("(3 merges, 2 green)", out)


if __name__ == "__main__":
    unittest.main()
