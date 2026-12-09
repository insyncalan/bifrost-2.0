"""W9-4a: the daily release cut reads GitHub at cut time through the Dum-E READ ops (release.list, commit.get, commit.list, commit.checks, pr.list, pr.diff), not the Keeper snapshot.
The replies below are built from the reply shapes the tower's Dum-E gave on 28-11 (relayed, the raw JSON file was not on this box). Any read that fails or is incomplete = NOT CHECKED, no cut."""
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
SINCE = "2026-11-27T20:00:00Z"
T = "e5" * 20   # a release tag commit on the cut branch, never in main; its first parent is L


def ok(detail):
    return detail


GREEN = [("Tests", "success"), ("Scan", "success"), ("Screenshots", "failure")]


def runs(table, per=100):
    """a run.list reply: table {sha: [(workflow name, conclusion)]}, newest first, every run completed"""
    return {"runs": [{"id": i, "name": n, "conclusion": c, "status": "completed", "head_sha": sha, "created_at": "2026-11-28T08:%02d:00Z" % (59 - i), "event": "push", "head_branch": "main"}
                     for i, (sha, pairs) in enumerate(table.items()) for n, c in pairs], "status": "done", "total": 9}


def pr(n, merge_sha, updated, merged="2026-11-28T09:00:00Z", title=None):
    return {"number": n, "title": title or "PR %d" % n, "state": "closed", "merge_commit_sha": merge_sha, "merged_at": merged, "updated_at": updated, "created_at": "2026-11-20T00:00:00Z"}


class Fake:
    """a reader that answers (op, target) from a table and records every call"""
    def __init__(self, over=None):
        self.calls = []
        self.t = {
            ("release.list", ""): {"complete": True, "count": 3, "releases": [{"tag_name": "v1.3.14", "draft": False}, {"tag_name": "v1.3.13", "draft": False}, {"tag_name": "v1.3.15", "draft": True}]},
            ("commit.get", "v1.3.14"): {"ref": "v1.3.14", "sha": L, "date": SINCE, "committer_date": SINCE},
            ("commit.list", ""): {"commits": [{"sha": C3, "date": "2026-11-28T08:00:00Z"}, {"sha": C2, "date": "2026-11-28T07:00:00Z"}, {"sha": C1, "date": "2026-11-28T06:00:00Z"},
                                              {"sha": L, "date": SINCE}], "count": 4, "rows_shown": 4, "complete": True, "truncated": False, "ref": "main"},
            ("run.list", ""): runs({C3: GREEN, C2: GREEN, C1: GREEN}),
            ("pr.list", ""): {"complete": False, "count": 900, "rows_shown": 300, "prs": [pr(21, C3, "2026-11-28T08:30:00Z"), pr(20, C2, "2026-11-28T07:30:00Z"),
                                                                                       pr(5, "f" * 40, "2026-11-20T00:00:00Z", merged="2026-11-20T00:00:00Z")]},
            ("pr.diff", "21"): {"pr": 21, "truncated": False, "file_list": [{"filename": "src/clark/app.py", "status": "modified"}]},
            ("pr.diff", "20"): {"pr": 20, "truncated": False, "file_list": [{"filename": "docs/a.md", "status": "added"}]},
        }
        self.t.update(over or {})

    def read(self, op, target, payload):
        self.calls.append((op, target, payload))
        key = (op, target)
        if op in ("commit.list", "pr.list", "release.list", "run.list"):
            key = (op, "")
        v = self.t.get(key)
        if isinstance(v, Exception):
            raise v
        if v is None:
            raise dc.ReadFailed(op, {"status": "failed", "detail": {"error": "HTTP 422 No commit found for SHA: %s" % target, "kind": "bad_payload"}})
        return v


class Cut(unittest.TestCase):
    def run_cut(self, reader, *args, last_cut=None, train=True):
        with tempfile.TemporaryDirectory() as st:
            if train:
                with open(os.path.join(st, "train.json"), "w") as fh:
                    json.dump({"line": "1.3", "next_patch": 0}, fh)
            if last_cut:
                with open(os.path.join(st, "last_cut.json"), "w") as fh:
                    json.dump(last_cut, fh)
            old = dc.STATE, dc.DUME
            dc.STATE, dc.DUME = st, False
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    dc.cli(["--no-send", "--cutoff", "2026-11-28T12:00:00Z", *args], reader)
            finally:
                dc.STATE, dc.DUME = old
            return buf.getvalue()

    def test_a_cut_is_possible_from_live_reads_with_no_keeper_snapshot_anywhere(self):
        r = Fake()
        out = self.run_cut(r)
        self.assertIn("would cut v1.3.15: branch release-v1.3.15 and tag v1.3.15-rc1 on %s" % C3[:8], out)
        self.assertIn("1 user-visible: #21", out)
        self.assertNotIn("keeper_snap", sys.modules)
        self.assertEqual({op for op, _, _ in r.calls}, {"release.list", "commit.get", "commit.list", "run.list", "pr.list", "pr.diff"})

    def test_a_stale_keeper_snapshot_file_is_neither_read_nor_needed(self):
        with tempfile.TemporaryDirectory() as home:
            with open(os.path.join(home, "keeper-snap-cut.json"), "w") as fh:
                fh.write("{}")
            os.utime(os.path.join(home, "keeper-snap-cut.json"), (1, 1))
            self.assertIn("would cut v1.3.15", self.run_cut(Fake()))
        with open(dc.__file__) as fh:
            self.assertNotIn("keeper_snap", fh.read().split('"""')[2])      # no import or call of the snapshot reader in the code

    def test_a_failed_read_is_not_checked_and_nothing_is_cut(self):
        for op_key in (("release.list", ""), ("commit.list", ""), ("pr.list", ""), ("pr.diff", "21"), ("run.list", "")):
            r = Fake({op_key: dc.ReadFailed(op_key[0], {"status": "error"})})
            out = self.run_cut(r)
            self.assertIn("NOT CHECKED", out, op_key)
            self.assertNotIn("would cut", out, op_key)

    def test_an_incomplete_commit_list_or_release_list_or_a_truncated_diff_is_not_checked(self):
        cl = dict(Fake().t[("commit.list", "")], complete=False, count=1000, rows_shown=300)
        self.assertIn("NOT CHECKED", self.run_cut(Fake({("commit.list", ""): cl})))
        self.assertIn("NOT CHECKED", self.run_cut(Fake({("release.list", ""): {"complete": False, "count": 40, "releases": []}})))
        self.assertIn("NOT CHECKED", self.run_cut(Fake({("pr.diff", "21"): {"pr": 21, "truncated": True, "file_list": []}})))

    def test_the_merged_pr_list_must_reach_back_to_the_last_release_or_it_is_not_checked(self):
        prs = [pr(21, C3, "2026-11-28T08:30:00Z"), pr(20, C2, "2026-11-28T07:30:00Z")]       # oldest entry is newer than the last release: older merges may be cut off
        self.assertIn("NOT CHECKED", self.run_cut(Fake({("pr.list", ""): {"complete": False, "count": 900, "rows_shown": 300, "prs": prs}})))
        self.assertIn("would cut", self.run_cut(Fake({("pr.list", ""): {"complete": True, "count": 2, "rows_shown": 2, "prs": prs}})))

    def test_a_head_without_tests_and_scan_green_is_skipped_for_the_next_green_one(self):
        r = Fake({("run.list", ""): runs({C3: [("Tests", "success")], C2: GREEN, C1: GREEN}),
                  ("pr.diff", "20"): {"pr": 20, "truncated": False, "file_list": [{"filename": "clark.command"}]}})
        out = self.run_cut(r)
        self.assertIn("would cut v1.3.15: branch release-v1.3.15 and tag v1.3.15-rc1 on %s" % C2[:8], out)

    def test_check_runs_are_not_the_source_a_head_with_only_scan_and_argos_check_runs_is_judged_on_its_workflow_runs(self):
        r = Fake({("commit.checks", C3): {"check_runs": [{"name": "Scan", "status": "completed", "conclusion": "success"}]}})
        out = self.run_cut(r)
        self.assertIn("would cut", out)
        self.assertFalse([c for c in r.calls if c[0] == "commit.checks"])

    def test_the_run_list_must_reach_back_to_the_last_release_or_it_is_not_checked(self):
        full = runs({C3: GREEN})
        full["runs"] = (full["runs"] * 40)[:100]          # a full page, every run newer than the last release: older runs may be on the next page
        self.assertIn("NOT CHECKED", self.run_cut(Fake({("run.list", ""): full})))
        self.assertIn("NOT CHECKED", self.run_cut(Fake({("run.list", ""): {"status": "done"}})))

    def test_a_rerun_counts_by_its_newest_attempt_and_an_unfinished_run_is_not_a_success(self):
        old = runs({C3: GREEN, C2: GREEN})
        for r in old["runs"]:
            if r["head_sha"] == C3 and r["name"] == "Tests":
                r["status"], r["conclusion"] = "in_progress", None
        self.assertIn("on %s" % C2[:8], self.run_cut(Fake({("run.list", ""): old, ("pr.diff", "20"): {"pr": 20, "truncated": False, "file_list": [{"filename": "clark.command"}]}})))

    # 06-12: clark Tests no longer runs on push to main (only schedule and workflow_dispatch); Scan still runs on push.
    def evruns(self, sha, rows):
        """rows [(workflow, event, conclusion, minute)] -> a run.list reply for one head, newest minute last written wins by created_at"""
        return {"status": "done", "runs": [{"id": i, "name": n, "event": e, "conclusion": c, "status": "completed", "head_sha": sha,
                                            "created_at": "2026-11-28T08:%02d:00Z" % m, "head_branch": "main"} for i, (n, e, c, m) in enumerate(rows)]}

    def cut_sha(self, reply):
        out = self.run_cut(Fake({("run.list", ""): reply}))
        return out

    def test_tests_on_schedule_and_scan_on_push_is_green(self):
        out = self.cut_sha(self.evruns(C3, [("Tests", "schedule", "success", 10), ("Scan", "push", "success", 5)]))
        self.assertIn("on %s" % C3[:8], out)

    def test_tests_on_dispatch_and_scan_on_push_is_green(self):
        self.assertIn("on %s" % C3[:8], self.cut_sha(self.evruns(C3, [("Tests", "workflow_dispatch", "success", 10), ("Scan", "push", "success", 5)])))

    def test_tests_dispatch_failure_is_not_green(self):
        out = self.cut_sha(self.evruns(C3, [("Tests", "workflow_dispatch", "failure", 10), ("Scan", "push", "success", 5)]))
        self.assertIn("NO GREEN COMMIT", out)

    def test_a_failure_newer_than_a_success_on_the_same_sha_is_not_green_across_events(self):
        out = self.cut_sha(self.evruns(C3, [("Tests", "schedule", "success", 5), ("Tests", "workflow_dispatch", "failure", 20), ("Scan", "push", "success", 5)]))
        self.assertIn("NO GREEN COMMIT", out)
        out = self.cut_sha(self.evruns(C3, [("Tests", "schedule", "failure", 5), ("Tests", "workflow_dispatch", "success", 20), ("Scan", "push", "success", 5)]))
        self.assertIn("on %s" % C3[:8], out)

    def test_tests_missing_is_not_green(self):
        self.assertIn("NO GREEN COMMIT", self.cut_sha(self.evruns(C3, [("Scan", "push", "success", 5)])))

    def test_scan_must_be_a_push_run_and_tests_on_a_pull_request_does_not_count(self):
        self.assertIn("NO GREEN COMMIT", self.cut_sha(self.evruns(C3, [("Tests", "schedule", "success", 10), ("Scan", "schedule", "success", 5)])))
        self.assertIn("NO GREEN COMMIT", self.cut_sha(self.evruns(C3, [("Tests", "pull_request", "success", 10), ("Scan", "push", "success", 5)])))

    def test_old_push_only_behaviour_is_still_green(self):
        self.assertIn("on %s" % C3[:8], self.cut_sha(self.evruns(C3, [("Tests", "push", "success", 10), ("Scan", "push", "success", 5)])))

    def test_run_list_is_read_without_an_event_filter_so_one_read_covers_all_three_events(self):
        r = Fake()
        self.run_cut(r)
        reads = [c[2] for c in r.calls if c[0] == "run.list"]
        self.assertTrue(reads)
        for p in reads:
            self.assertEqual(p.get("branch"), "main")
            self.assertNotIn("event", p)

    def test_a_file_moved_out_of_src_clark_is_user_visible_by_its_previous_name(self):
        r = Fake({("pr.diff", "21"): {"pr": 21, "truncated": False, "file_list": [{"filename": "docs/app.py", "previous_filename": "src/clark/app.py", "status": "renamed"}]}})
        self.assertIn("1 user-visible: #21", self.run_cut(r))

    def test_the_requester_is_not_a_person_name(self):
        self.assertEqual(dc.DumeReader.requester, "daily_cut")

    def test_the_base_line_names_its_source(self):
        self.assertIn("base from release.list", self.run_cut(Fake()))

    def test_no_green_commit_means_no_cut_and_head_any_does_not_read_checks(self):
        none = {("run.list", ""): runs({s: [("Tests", "failure"), ("Scan", "success")] for s in (C3, C2, C1)})}
        out = self.run_cut(Fake(none))
        self.assertIn("NO GREEN COMMIT", out)
        self.assertNotIn("would cut", out)
        r = Fake(none)
        out = self.run_cut(r, "--head-any")
        self.assertIn("would cut v1.3.15: branch cut-v1.3.15", out)
        self.assertFalse([c for c in r.calls if c[0] in ("run.list", "commit.checks")])

    def test_no_user_visible_item_or_below_the_minimum_is_no_cut(self):
        docs = {("pr.diff", "21"): {"pr": 21, "truncated": False, "file_list": [{"filename": "docs/b.md"}]}}
        self.assertIn("0 user-visible", self.run_cut(Fake(docs)))
        self.assertIn("below this run's minimum 5", self.run_cut(Fake(), "--min", "5"))

    def test_a_taken_rc_name_goes_to_the_next_and_a_failed_probe_is_not_checked(self):
        r = Fake({("commit.get", "v1.3.15-rc1"): {"ref": "v1.3.15-rc1", "sha": C2}})
        self.assertIn("tag v1.3.15-rc2", self.run_cut(r))
        r = Fake({("commit.get", "v1.3.15-rc1"): dc.ReadFailed("commit.get", {"status": "failed", "detail": {"error": "HTTP 500 boom", "kind": "server"}})})
        out = self.run_cut(r)
        self.assertIn("NOT CHECKED", out)
        self.assertNotIn("would cut", out)

    def test_an_unpublished_cut_in_last_cut_json_is_the_base(self):
        t = Fake({("commit.get", C1): {"ref": C1, "sha": C1, "date": "2026-11-28T06:00:00Z", "committer_date": "2026-11-28T06:00:00Z"}})
        out = self.run_cut(t, last_cut={"sha": C1, "version": "1.3.15"})
        self.assertIn("would cut v1.3.16", out)
        self.assertIn("last release v1.3.15", out)

    def off_main(self, parents, over=None):
        """the tag v1.3.14 points at T (not in commit.list main); commit.get of L answers as the parent"""
        t = {("commit.get", "v1.3.14"): {"ref": "v1.3.14", "sha": T, "date": "2026-11-27T21:00:00Z", "committer_date": "2026-11-27T21:00:00Z", "parents": parents},
             ("commit.get", L): {"ref": L, "sha": L, "date": SINCE, "committer_date": SINCE, "parents": []}}
        t.update(over or {})
        return Fake(t)

    def test_a_tag_commit_off_main_uses_its_first_parent_as_the_base(self):
        r = self.off_main([L, C1])
        out = self.run_cut(r)
        self.assertNotIn("NOT CHECKED", out)
        self.assertIn("would cut v1.3.15: branch release-v1.3.15 and tag v1.3.15-rc1 on %s" % C3[:8], out)
        self.assertIn("1 user-visible: #21", out)
        self.assertEqual([c[1] for c in r.calls if c[0] == "commit.get"][:2], ["v1.3.14", L])
        self.assertEqual([c[2]["since"] for c in r.calls if c[0] == "commit.list"][-1], SINCE)

    def test_a_tag_commit_that_is_in_main_makes_no_parent_read(self):
        r = Fake({("commit.get", "v1.3.14"): {"ref": "v1.3.14", "sha": L, "date": SINCE, "committer_date": SINCE, "parents": [C1]}})
        self.assertIn("would cut", self.run_cut(r))
        self.assertNotIn(C1, [c[1] for c in r.calls])   # 0 reads of the tag commit's parent
        self.assertEqual(len([c for c in r.calls if c[0] == "commit.list"]), 1)

    def test_the_base_line_names_the_tag_the_tag_commit_and_the_parent(self):
        out = self.run_cut(self.off_main([L]))
        line = [x for x in out.splitlines() if "last release" in x][0]
        self.assertIn("v1.3.14", line)
        self.assertIn(T[:8], line)
        self.assertIn("parent " + L[:8], line)

    def test_an_unreadable_or_off_main_parent_is_not_checked_and_nothing_is_cut(self):
        cases = {"unreadable parent": self.off_main([L], {("commit.get", L): dc.ReadFailed("commit.get", {"status": "error"})}),
                 "no parents list": Fake({("commit.get", "v1.3.14"): {"ref": "v1.3.14", "sha": T, "date": SINCE, "committer_date": SINCE}}),
                 "parent not in main": self.off_main(["9" * 40], {("commit.get", "9" * 40): {"ref": "9" * 40, "sha": "9" * 40, "date": SINCE}})}
        for name, r in cases.items():
            out = self.run_cut(r)
            self.assertIn("NOT CHECKED", out, name)
            self.assertIn("v1.3.14", out, name)
            self.assertIn(T[:8], out, name)
            self.assertIn("parent", out, name)   # its own named line, not the line for a base that is off main
            self.assertNotIn("would cut", out, name)
            self.assertEqual({c[0] for c in r.calls} - {"release.list", "commit.get", "commit.list"}, set(), name)

    def test_a_hostile_parent_list_is_not_checked_without_a_crash(self):
        for name, parents in {"string": L, "bool": True, "numbers": [1, 2], "long sha": ["a" * 100000]}.items():
            out = self.run_cut(self.off_main(parents))
            self.assertIn("NOT CHECKED", out, name)
            self.assertIn("parent", out, name)
            self.assertNotIn("would cut", out, name)
            self.assertNotIn("Traceback", out, name)

    def test_apply_creates_the_branch_and_the_rc_through_dume_and_records_the_cut(self):
        sent = []

        class Client:
            @staticmethod
            def send(op, repo, target, payload, requester, key, **kw):
                sent.append((op, repo, payload["steps"], key))
                return {"status": "done", "detail": {}}

            @staticmethod
            def ok(res):
                return res.get("status") in ("done", "noop")

        with tempfile.TemporaryDirectory() as st:
            with open(os.path.join(st, "train.json"), "w") as fh:
                json.dump({"line": "1.3", "next_patch": 0}, fh)
            old = dc.STATE, dc.DUME, dc.dume_client
            dc.STATE, dc.DUME, dc.dume_client = st, True, Client
            try:
                with contextlib.redirect_stdout(io.StringIO()) as buf:
                    dc.cli(["--no-send", "--apply", "--cutoff", "2026-11-28T12:00:00Z"], Fake())
            finally:
                dc.STATE, dc.DUME, dc.dume_client = old
            with open(os.path.join(st, "last_cut.json")) as fh:
                self.assertEqual(json.load(fh), {"sha": C3, "version": "1.3.15"})
            with open(os.path.join(st, "train.json")) as fh:
                self.assertEqual(json.load(fh)["next_patch"], 1)
        self.assertIn("DONE: branch and tag created", buf.getvalue())
        self.assertEqual([(o, r, [x["payload"]["ref"] for x in steps]) for o, r, steps, _ in sent], [("batch", "code", ["refs/heads/release-v1.3.15", "refs/tags/v1.3.15-rc1"])])

    def test_the_rule_for_a_user_visible_file(self):
        self.assertTrue(dc.user_visible(["src/clark/app.py"]))
        self.assertTrue(dc.user_visible(["clark.command"]))
        for only in (["docs/a.md"], [".github/w.yml"], ["dev/x.py"], ["tests/t.py"], ["src/clark/tests/t.py"], ["src/clark/test_a.py"], []):
            self.assertFalse(dc.user_visible(only), only)


if __name__ == "__main__":
    unittest.main()
