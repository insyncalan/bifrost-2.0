"""P7-04: Mergify merges exactly the sha it tested, proven on the collector's OWN path (not the replay tool's built queue).
The raw reads of the two real merges (clark#2507 / #2515, drafts #2510 / #2518; 27-11-2026) are in tests/fixtures/d1_real_27_11 (Dum-E replies + trees.json from git rev-parse).
A stub GitHub (answers by url, built from those raw reads only) is read by bifrost.hourly.Transport._merge_read, which builds MERGE_FACTS.queue (draft head, tree, conclusion) and runs the
Collector; the "Tests passed" check run of the draft goes through Collector._check; then merge_path.engine_events says MERGED, tested_sha, outside_pipeline, sha_mismatch.
LIMIT: the raw reads carry no pr.get of #2507 / #2515 themselves: that PR (number, merged flag, merge sha, merger, head) is derived from the merge commit's commit.get (message, parents, author, date).
Run: cd engine && python3 -m unittest tests.test_p7_04_collector_queue"""
import json
import os
import re
import shutil
import tempfile
import unittest

from bifrost import hourly, merge_path
from bifrost.collector import Collector

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "d1_real_27_11")
REPO = "insyncalan/clark"
REAL = {2507: (2510, "cdaca924", "3c797b05"), 2515: (2518, "0e3ea802", "d7648cf0")}      # PR: (draft pr, draft head sha8, merge sha8)


def detail(d, name):
    with open(os.path.join(d, name), encoding="utf-8") as f:
        return json.load(f)["detail"]


class Raw:
    """GitHub answers by url, from the raw reads in directory d only."""
    def __init__(self, d):
        self.d = d
        with open(os.path.join(d, "trees.json"), encoding="utf-8") as f:
            self.trees = json.load(f)["trees"]
        self.commits = {c["sha"]: c for c in (detail(d, n) for n in os.listdir(d) if n.startswith("commit_get_"))}

    def commit(self, sha8):
        return next(c for s, c in self.commits.items() if s.startswith(sha8))

    def tree(self, sha):
        return self.trees.get(sha) or self.trees.get(sha[:8])

    def pr(self, n):
        mc = self.commit(REAL[n][2])
        ref = re.search(r"from \S+/(\S+)$", mc["message"]).group(1)
        return {"number": n, "title": None, "state": "closed", "merged": True, "merged_at": mc["date"], "merge_commit_sha": mc["sha"], "merged_by": {"login": mc["author"]},
                "html_url": "https://github.com/%s/pull/%s" % (REPO, n), "head": {"sha": mc["parents"][1], "ref": ref}, "base": {"repo": {"full_name": REPO}}, "updated_at": mc["date"]}

    def draft(self, n):
        p = detail(self.d, "pr_get_%s.out" % REAL[n][0])["pr"]
        return {"number": p["number"], "title": p["title"], "state": p["state"], "created_at": p["created_at"], "head": {"sha": p["head_sha"], "ref": p["head_ref"]}}

    def __call__(self, method, url, headers, data=None):
        path = url.split("api.github.com", 1)[1]
        for n, (dpr, dhead, msha) in REAL.items():
            if path.endswith("/pulls/%s" % n):
                return 200, None, self.pr(n)
            m = re.search(r"/git/commits/(\w+)$", path)
            if m and self.tree(m.group(1)):
                return 200, None, {"sha": m.group(1), "tree": {"sha": self.tree(m.group(1))}}
            m = re.search(r"/commits/(\w+)/check-runs", path)
            if m and m.group(1).startswith(dhead):
                return 200, None, {"check_runs": detail(self.d, "commit_checks_%s.out" % dhead)["check_runs"]}
        if "/pulls?state=closed" in path:
            return 200, None, [self.draft(n) for n in REAL]
        return 404, None, None      # pulls/N/files: not in the raw reads, so files is not read (None)


def merge_lines(http, n):
    t = hourly.Transport(http, "tok", [REPO], "o", 3, {})
    lines, _ = t._merge_read(REPO, n)
    return lines


def tests_passed_item(raw, n):
    """The draft's "Tests passed" check run (raw read) as the webhook item the collector's _check takes."""
    dpr, dhead, _ = REAL[n]
    run = next(r for r in detail(raw.d, "commit_checks_%s.out" % dhead)["check_runs"] if r["name"] == merge_path.COMBINED)
    return {"event": "check_run", "payload": {"sender": {"login": "github-actions[bot]"}, "check_run": {
        "status": run["status"], "conclusion": run["conclusion"], "completed_at": run["completed_at"], "name": run["name"], "id": int(run["details_url"].split("/runs/")[1].split("/")[0]),
        "html_url": run["details_url"], "head_sha": raw.draft(n)["head"]["sha"], "app": {"slug": run["app"]}, "pull_requests": [{"number": dpr}], "check_suite": {"head_branch": raw.draft(n)["head"]["ref"]}}}}


def events(raw, n):
    out = []
    Collector(out.append).ingest(tests_passed_item(raw, n))
    return out + merge_lines(raw, n)


def merged_event(evs):
    return [e for e in merge_path.engine_events(evs) if e["type"] == "MERGED"][0]


class CollectorQueue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.d = os.path.join(self.tmp, "raw")
        shutil.copytree(FIX, self.d)

    def test_collector_builds_the_queue_fact_from_the_raw_reads(self):
        raw = Raw(self.d)
        for n, (dpr, dhead, msha) in REAL.items():
            line = [l for l in merge_lines(raw, n) if l.get("name") == "MERGE_FACTS"][0]
            q, dc = line["queue"], raw.commit(dhead)
            self.assertEqual((q["pr"], q["head_sha"], q["tree"], q["conclusion"]), (dpr, dc["sha"], raw.tree(dc["sha"]), "success"), n)
            self.assertEqual(line["tree"], raw.tree(raw.commit(msha)["sha"]), n)

    def test_real_merges_are_merged_inside_the_pipeline_with_the_tested_sha(self):
        raw = Raw(self.d)
        for n, (dpr, dhead, msha) in REAL.items():
            e = merged_event(events(raw, n))
            self.assertEqual((e["merge_sha"], e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]),
                             (raw.commit(msha)["sha"], raw.commit(dhead)["sha"], False, False), n)

    def test_hostile_the_merge_tree_changed_is_a_sha_mismatch(self):
        for n, (dpr, dhead, msha) in REAL.items():
            hostile = os.path.join(self.tmp, "hostile%s" % n)
            shutil.copytree(FIX, hostile)
            path = os.path.join(hostile, "trees.json")
            with open(path, encoding="utf-8") as f:
                t = json.load(f)
            for k in list(t["trees"]):
                if raw_sha(k, msha):
                    t["trees"][k] = "e" * 40
            with open(path, "w", encoding="utf-8") as f:
                json.dump(t, f)
            e = merged_event(events(Raw(hostile), n))
            self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True), n)

    def test_tests_passed_on_a_non_queue_branch_stays_ci_result(self):
        raw = Raw(self.d)
        for branch in ("team-cap-p7-04-27-11", "feature/x", "mergify/other/x", None):
            item = tests_passed_item(raw, 2507)
            item["payload"]["check_run"]["check_suite"]["head_branch"] = branch
            item["payload"]["check_run"]["app"] = {"slug": "github-actions"}
            out = []
            Collector(out.append).ingest(item)
            self.assertEqual([e["name"] for e in out], ["CI_RESULT"], branch)

    def test_other_check_names_on_a_queue_branch_stay_ci_result(self):
        raw = Raw(self.d)
        for name in ("lint", "Tests passed2", "tests passed", "Tests passed "):
            item = tests_passed_item(raw, 2507)
            item["payload"]["check_run"]["name"] = name
            item["payload"]["check_run"]["app"] = {"slug": "github-actions"}
            self.assertTrue(item["payload"]["check_run"]["check_suite"]["head_branch"].startswith("mergify/merge-queue/"))
            out = []
            Collector(out.append).ingest(item)
            self.assertEqual([e["name"] for e in out], ["CI_RESULT"], name)

    def test_tests_passed_on_the_queue_branch_is_mergify_result(self):
        out = []
        Collector(out.append).ingest(tests_passed_item(Raw(self.d), 2507))
        self.assertEqual([e["name"] for e in out], ["MERGIFY_RESULT"])


def raw_sha(key, sha8):
    return key.startswith(sha8)
