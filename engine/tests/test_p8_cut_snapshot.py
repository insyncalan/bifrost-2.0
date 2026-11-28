"""P8 snapshot builder, 27-11: engine/release/cut_snapshot.py builds the snapshot cut_plan.py reads, and the "Mergify green" value per main sha,
from GitHub facts read ONLY through an injected request(op, payload) (Dum-E read ops).
The fixture is the real queue run read on 27-11 (repo insyncalan/clark, read only): PR 2504 merged by the Mergify bot as 3a411558, draft PR 2505 on
mergify/merge-queue/2980589793 with head 87bc5cff, "Tests passed" success on 87bc5cff, tree 03dd0c2b on both; PR 2502 merged by a person.
The fake request answers in the consumer's real shapes only (dume_consumer: op_pr_list_state rows have user and merged_by None, op_pr_get has merged_by, op_commit_get has tree,
op_commit_checks, op_release_list); nothing is invented.
LIMIT: no network, no real Dum-E request, no real Mergify run: recorded JSON and a scratch git repo only."""
import copy
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT / "tower"))
import cut_plan  # noqa: E402
import cut_snapshot as S  # noqa: E402
import dume_queue as Q  # noqa: E402

BOT = "mergify[bot]"
OLD = "0" * 40
M = "3a41155846fe1ac2ebdf4aacbedb915fa81c09b9"       # PR 2504 merge commit
T = "87bc5cff7a35c32890d38f94167ddc715a206d62"       # draft PR 2505 head
P_HEAD = "b7837ff3e8e804e293e6ec9571adeb1ea7d7be87"
BASE = "38af894f45b75ed1a0348ac8729fed716c90725b"
TREE = "03dd0c2bd542216194be5d16ec170e3122d90184"
HAND = "bc965184ddad2044a4f0659649812f8a06827e80"     # PR 2502 merge commit (a person merged it)
RUN = "https://github.com/insyncalan/clark/actions/runs/45961955722/job/140388639344"


def pr_row(n, title, head, ref, draft, merged_at, msha, merged_by, user, state="closed"):
    """a pr row as dume_consumer.pr_row gives it (without body, plus body_len); merged_by is the truth: pr.list shows None, pr.get shows it."""
    return {"number": n, "title": title, "state": state, "draft": draft, "head_sha": head, "head_ref": ref, "base_ref": "main", "mergeable": None,
            "mergeable_state": None, "created_at": "2026-11-27T05:00:00Z", "labels": [], "updated_at": merged_at or "2026-11-27T08:15:00Z", "closed_at": merged_at,
            "merged_at": merged_at, "merge_commit_sha": msha, "html_url": "https://github.com/insyncalan/clark/pull/%d" % n, "body_len": 10,
            "merged_by": merged_by, "user": user}


REAL_PRS = [
    pr_row(2505, "merge queue: merged #2504: Flaky-test ledger (merge-queue probe)", T, "mergify/merge-queue/2980589793", True, None, "6fa84ee180a754e5310188db0fc05a60aff193d0", None, BOT),
    pr_row(2504, "Flaky-test ledger: where a twice-flaky file goes", P_HEAD, "team-parker-mergify-probe", False, "2026-11-27T08:14:45Z", M, BOT, "owner-account"),
    pr_row(2502, "Bifrost 2.0 P12: the pre-CI compile test passes", "08df7644ece1857541a04d953d0f5546928b990f", "team-parker-p12-nightly-39", False, "2026-11-27T05:40:21Z", HAND, "owner-account", "owner-account"),
]
REAL_CHECKS = {T: [{"name": "bifrost-point-map", "status": "completed", "conclusion": "success", "details_url": "x"},
                   {"name": "Tests passed", "status": "completed", "conclusion": "success", "app": "github-actions", "details_url": RUN}]}
REAL_COMMITS = {M: {"parents": [BASE, P_HEAD], "tree": TREE}, T: {"parents": [BASE, P_HEAD], "tree": TREE}}
RELEASES = [{"tag_name": "v1.0.0", "name": "clark 1.0.0", "draft": False, "prerelease": False, "published_at": "2026-11-26T20:30:00Z", "target_commitish": "main", "html_url": "u"}]
TAG_COMMIT = {"sha": OLD, "date": "2026-11-26T20:00:00Z", "committer_date": "2026-11-26T20:00:00Z", "author": "x", "message": "release 1.0.0", "parents": []}


class World:
    """a fake request(op, payload): answers {"status", "detail"} like the consumer; `down` = ops answered failed; `boom` = ops that raise."""
    def __init__(self, prs=None, checks=None, commits=None, down=(), boom=(), no_tree=False):
        self.prs, self.checks, self.commits = copy.deepcopy(prs if prs is not None else REAL_PRS), copy.deepcopy(checks if checks is not None else REAL_CHECKS), copy.deepcopy(commits if commits is not None else REAL_COMMITS)
        self.down, self.boom, self.no_tree, self.sent = set(down), set(boom), no_tree, []

    def __call__(self, op, payload, target=""):
        self.sent.append((op, copy.deepcopy(payload), target))
        key = (op, payload.get("sha") or payload.get("ref") or target)
        if key in self.boom or op in self.boom:
            raise TimeoutError("no answer in 90 s")
        if key in self.down or op in self.down:
            return {"status": "failed", "detail": {"error": "HTTP 502 Bad Gateway"}}
        if op == "pr.list":
            rows = copy.deepcopy(self.prs)
            for r in rows:
                r["merged_by"] = None                       # GitHub's list endpoint does not return merged_by
            return {"status": "done", "detail": {"state": payload["state"], "count": len(rows), "pages": 1, "complete": True, "prs": rows}}
        if op == "pr.get":
            row = next((r for r in self.prs if str(r["number"]) == target), None)
            if row is None:
                return {"status": "failed", "detail": {"error": "HTTP 404 Not Found"}}
            return {"status": "done", "detail": {"pr": dict(row, merged=bool(row["merged_at"]), body_head="b", store="pr.code.%s" % target), "store": "pr.code.%s" % target}}
        if op == "release.list":
            return {"status": "done", "detail": {"count": 1, "pages": 1, "complete": True, "releases": RELEASES}}
        if op == "commit.get":
            ref = payload["ref"]
            if ref == "v1.0.0":
                return {"status": "done", "detail": dict(TAG_COMMIT, ref=ref)}
            c = self.commits.get(ref)
            if c is None:
                return {"status": "failed", "detail": {"error": "HTTP 404 Not Found"}}
            d = {"ref": ref, "sha": ref, "date": "2026-11-27T08:00:00Z", "committer_date": "2026-11-27T08:00:00Z", "author": "x", "message": "m", "parents": c["parents"]}
            d["tree"] = None if self.no_tree else c["tree"]
            return {"status": "done", "detail": d}
        if op == "commit.checks":
            runs = self.checks.get(payload["sha"], [])
            return {"status": "done", "detail": {"sha": payload["sha"], "check_runs": runs, "check_total": len(runs), "pages": 1, "complete": True, "combined_state": "success", "statuses": []}}
        raise AssertionError(op)


def merge_of(n, sha, by=BOT, title="t"):
    return {"pr": n, "merge_sha": sha, "merged_by": by, "title": title}


class Snapshot(unittest.TestCase):
    def test_1_the_real_example_is_green_with_tested_sha_and_draft(self):
        for title in ("merge queue: merged #2504: Flaky-test ledger", "merge queue: checking #2504 on main (38af894f)"):   # GitHub retitles the draft after the merge: both forms
            prs = copy.deepcopy(REAL_PRS)
            prs[0]["title"] = title
            g = S.mergify_green(World(prs=prs), merge_of(2504, M))
            self.assertEqual((g["sha"], g["mergify"], g["tested_sha"], g["draft_pr"]), (M, "success", T, 2505), g)
            self.assertEqual(g["run"], RUN)
        both = S.mergify_green(World(), merge_of(2502, HAND, by="owner-account"))
        self.assertIsNone(both["mergify"])

    def test_2_a_merge_by_a_person_is_not_green(self):
        g = S.mergify_green(World(), merge_of(2502, HAND, by="owner-account"))
        self.assertEqual((g["mergify"], g["tested_sha"], g["draft_pr"]), (None, None, None))
        self.assertIn("merged by a person", g["why"])

    def test_3_bot_merge_with_no_draft_is_not_green(self):
        g = S.mergify_green(World(prs=[r for r in REAL_PRS if r["number"] != 2505]), merge_of(2504, M))
        self.assertIsNone(g["mergify"])
        self.assertIn("no Mergify merge-queue draft", g["why"])
        wrong = copy.deepcopy(REAL_PRS)
        wrong[0]["head_ref"] = "someone/else"                   # a draft on another branch is not the queue's
        self.assertIsNone(S.mergify_green(World(prs=wrong), merge_of(2504, M))["mergify"])

    def test_4_tests_passed_failure_or_missing_on_the_draft_is_not_green(self):
        for runs, word in (([{"name": "Tests passed", "status": "completed", "conclusion": "failure", "details_url": RUN}], "failure"),
                           ([{"name": "bifrost-point-map", "status": "completed", "conclusion": "success"}], "missing"),
                           ([{"name": "Tests passed", "status": "in_progress", "conclusion": None}], "in_progress")):
            g = S.mergify_green(World(checks={T: runs}), merge_of(2504, M))
            self.assertIsNone(g["mergify"])
            self.assertIn(word, g["why"])
            self.assertEqual(g["tested_sha"], T)
        # "Tests passed" on M or on P's head never counts: only T is asked about
        w = World(checks={M: REAL_CHECKS[T], P_HEAD: REAL_CHECKS[T]})
        self.assertIsNone(S.mergify_green(w, merge_of(2504, M))["mergify"])
        self.assertEqual({p["sha"] for o, p, _ in w.sent if o == "commit.checks"}, {T})

    def test_5_trees_that_differ_are_not_green(self):
        commits = copy.deepcopy(REAL_COMMITS)
        commits[T]["tree"] = "f" * 40
        g = S.mergify_green(World(commits=commits), merge_of(2504, M))
        self.assertIsNone(g["mergify"])
        self.assertIn("trees differ", g["why"])

    def test_6_an_unreadable_fact_is_not_checked_and_never_loses_the_other_merges(self):
        two = copy.deepcopy(REAL_PRS)                              # a second bot-merged PR 2600 with its own draft 2601 and green run
        t2, m2 = "2" * 40, "3" * 40
        two += [pr_row(2600, "feat", "4" * 40, "x", False, "2026-11-27T09:00:00Z", m2, BOT, "u"),
                pr_row(2601, "merge queue: merged #2600: feat", t2, "mergify/merge-queue/1", True, None, "5" * 40, None, BOT)]
        checks = {**REAL_CHECKS, t2: REAL_CHECKS[T]}
        commits = {**REAL_COMMITS, m2: {"parents": [], "tree": "9" * 40}, t2: {"parents": [], "tree": "9" * 40}}
        for kw in ({"down": [("commit.checks", T)]}, {"boom": [("commit.get", T)]}):
            w = World(prs=two, checks=checks, commits=commits, **kw)
            snap = S.build_snapshot(w)
            by = {c["sha"]: c for c in snap["main"]}
            self.assertIsNone(by[M]["mergify"])
            self.assertIn("not checked", by[M]["why"])
            self.assertEqual(by[m2]["mergify"], "success")          # the other merge is still read
        with self.assertRaises(S.SnapshotError):                    # without the PR list or the last release there is no snapshot at all
            S.build_snapshot(World(down=["pr.list"]))
        self.assertIn("not checked", S.mergify_green(World(down=["pr.list"]), merge_of(2504, M))["why"])

    def test_7_the_snapshot_goes_through_make_plan_and_the_plan_picks_the_newest_green_sha(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            shas = []
            for name in ("one", "two", "three"):
                Path(d, name).write_text(name)
                git("add", name)
                git("commit", "-q", "-m", name)
                shas.append(git("rev-parse", "HEAD"))
            c1, c2, c3 = shas
            prs, commits, checks = [], {}, {}
            for i, (n, sha, by) in enumerate(((11, c1, BOT), (12, c2, BOT), (13, c3, "owner-account")), 1):
                t = "%d" % i * 40
                prs.append(pr_row(n, "p%d" % n, "a" * 40, "b%d" % n, False, "2026-11-27T%02d:00:00Z" % (8 + i - 1), sha, by, "u"))
                prs.append(pr_row(n + 100, "merge queue: merged #%d: p" % n, t, "mergify/merge-queue/%d" % n, True, None, "e" * 40, None, BOT))
                commits[sha], commits[t] = {"parents": [], "tree": "7" * 40}, {"parents": [], "tree": "7" * 40}
                checks[t] = REAL_CHECKS[T]
            rows = {str(n): {"row": "r%d" % n, "files": ["src/clark/app.py"], "stage": "5"} for n in (11, 12, 13)}
            snap = S.build_snapshot(World(prs=prs, checks=checks, commits=commits), rows=rows, now="2026-11-27T12:00:00+04:00")
            self.assertEqual([c["sha"] for c in snap["main"]], [c3, c2, c1])             # newest first
            self.assertEqual([c["mergify"] for c in snap["main"]], [None, "success", "success"])
            self.assertEqual(snap["last_release"], {"tag": "v1.0.0", "sha": OLD, "date": "2026-11-26T20:00:00Z"})
            self.assertEqual((snap["ready"], snap["resolutions"], snap["epics"]), (None, None, None))      # no ledger here: the gate would say NOT CHECKED
            self.assertIn("NOT CHECKED", cut_plan.make_plan(snap, "2026-11-27T12:00:00+04:00", True, cut_plan.git_is_ancestor(d), main_ref="HEAD")["reason"])
            snap.update(ready=[{"lead": l, "sha": c2, "evidence": "ran the suite on the sha", "ready": True} for l in ("lead-a", "lead-b")], resolutions=[], epics=[])
            plan = cut_plan.make_plan(snap, "2026-11-27T12:00:00+04:00", True, cut_plan.git_is_ancestor(d), main_ref="HEAD")
            self.assertTrue(plan["cut"], plan["reason"])
            self.assertEqual(plan["sha"], c2)                      # c3 is newer but not green
            self.assertEqual((plan["user_visible"], plan["released"], plan["stays_5"]), (2, ["r12", "r11"], ["r13"]))
            bare = S.build_snapshot(World(prs=prs, checks=checks, commits=commits))        # no ledger rows: nothing counted, nothing released
            self.assertTrue(all(m["files"] == [] and m["stage"] == "unknown" and m["ledger_known"] is False for m in bare["merges"]))
            plain = cut_plan.make_plan(bare, "2026-11-27T12:00:00+04:00", True, cut_plan.git_is_ancestor(d), main_ref="HEAD")
            self.assertEqual((plain["user_visible"], plain["released"]), (0, []))

    def test_8_every_payload_sent_passes_the_real_validator(self):
        w = World()
        S.build_snapshot(w)
        self.assertEqual({o for o, _, _ in w.sent}, {"pr.list", "pr.get", "release.list", "commit.get", "commit.checks"})
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/st")
            Path(d, "st", "dume-allow.json").write_text("{}")
            with mock.patch.object(Q, "ST", d + "/st"):
                for op, payload, target in w.sent:            # payload AND target, as sent
                    Q.validate(Q.request(op, "code", target, payload, "jarvis", "p8 snapshot"))
                with self.assertRaises(Q.Invalid):                  # pr.get without the number as target is refused
                    Q.validate(Q.request("pr.get", "code", "", {}, "jarvis", "x"))
                with self.assertRaises(Q.Invalid):                  # the validator is real: a payload key it does not know is refused
                    Q.validate(Q.request("commit.get", "code", "", {"sha": M}, "jarvis", "x"))

    def test_9_a_fact_the_answer_lacks_is_not_green_with_a_why(self):
        g = S.mergify_green(World(), merge_of(2504, M, by=None))
        self.assertEqual((g["mergify"], "not checked" in g["why"], "merged_by" in g["why"]), (None, True, True), g)
        g = S.mergify_green(World(no_tree=True), merge_of(2504, M))
        self.assertEqual((g["mergify"], "tree" in g["why"], "not checked" in g["why"]), (None, True, True), g)
        short = copy.deepcopy(REAL_COMMITS)
        short[M]["tree"] = "03dd0c2b"                                      # a short tree sha is not a full 40-hex one
        self.assertIn("tree", S.mergify_green(World(commits=short), merge_of(2504, M))["why"])
        nouser = copy.deepcopy(REAL_PRS)
        nouser[0]["user"] = None
        self.assertIn("user", S.mergify_green(World(prs=nouser), merge_of(2504, M))["why"])
        bad = copy.deepcopy(REAL_PRS)
        bad[0]["user"] = "someone"
        self.assertIn("not by the Mergify bot", S.mergify_green(World(prs=bad), merge_of(2504, M))["why"])

    def test_10_merged_by_is_read_with_pr_get_and_the_pr_number_as_target(self):
        w = World()
        snap = S.build_snapshot(w)
        gets = [(p, t) for o, p, t in w.sent if o == "pr.get"]
        self.assertEqual(sorted(t for _, t in gets), ["2502", "2504"])
        self.assertTrue(all(p == {} for p, _ in gets))
        by = {m["pr"]: (m["merged_by"], m["merged_by_bot"]) for m in snap["merges"]}
        self.assertEqual(by, {2504: (BOT, True), 2502: ("owner-account", False)})
        down = S.build_snapshot(World(down=[("pr.get", "2504")]))
        c = {m["pr"]: m for m in down["merges"]}[2504]
        self.assertEqual((c["merged_by"], c["merged_by_bot"]), (None, None))
        g = {x["sha"]: x for x in down["main"]}[M]
        self.assertEqual(g["mergify"], None)
        self.assertIn("not checked", g["why"])


if __name__ == "__main__":
    unittest.main()
