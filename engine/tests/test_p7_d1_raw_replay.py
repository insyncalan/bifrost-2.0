"""P7 D1: the RAW Dum-E reads of the two real merges (clark#2507 / #2515, drafts #2510 / #2518, 27-11-2026) are replayed UNCHANGED through the collector.
The files are tests/fixtures/d1_real_27_11 (pr.get of the draft, commit.get of draft head and merge commit, commit.checks of the draft head, trees.json). They are copied to a temp dir
byte for byte and read with tools/replay_p7_d1_raw.load (one JSON line, a done reply with a detail). A stub GitHub answers by url from those files only; bifrost.hourly.Transport._merge_read
builds MERGE_FACTS.queue and runs the Collector (merge_facts=True), the draft's "Tests passed" run goes through Collector._check, merge_path.engine_events judges the merge.
A file that is empty, cut off, doubled or of the wrong shape is an unread answer (404): its fact is None / NOT CHECKED and the merge is never judged inside the pipeline.
LIMIT: the raw files carry no pr.get of #2507 / #2515: that PR is derived from the merge commit (message, parents, author, date), as in test_p7_04_collector_queue.
Run: cd engine && python3 -B -m unittest tests.test_p7_d1_raw_replay"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

from bifrost import hourly, merge_path
from bifrost.collector import Collector, rest_pr_item

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import replay_p7_d1_raw as rawtool  # noqa: E402

FIX = os.path.join(HERE, "fixtures", "d1_real_27_11")
REPO = "insyncalan/clark"
REAL = {2507: (2510, "cdaca924", "3c797b05"), 2515: (2518, "0e3ea802", "d7648cf0")}      # PR: (draft pr, draft head sha8, merge sha8)
SHAS = {"cdaca924": "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c", "0e3ea802": "0e3ea8027ca1ab60f708b33f5ab2685792160354",
        "3c797b05": "3c797b05f32c7c3c7d83bc17eddf58d6f0bc548a", "d7648cf0": "d7648cf079a957ca855059f7174f4d2deffa1a8c"}
TREES = {"2507": "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4", "2515": "334c4f9bb453575174833b12482e80d38cde7c86"}


class Raw:
    """GitHub answers by url, from the raw files of directory d. An unreadable file (rawtool.Unread) answers 404."""
    def __init__(self, d):
        self.d = d
        try:
            with open(os.path.join(d, "trees.json"), encoding="utf-8") as f:
                self.trees = json.load(f)["trees"]
        except (OSError, ValueError, KeyError):
            self.trees = {}

    def read(self, name):
        try:
            return rawtool.load(os.path.join(self.d, name))
        except rawtool.Unread:
            return None

    def commit(self, sha8):
        for n in sorted(os.listdir(self.d)):
            if n.startswith("commit_get_"):
                c = self.read(n)
                if c and c.get("sha", "").startswith(sha8):
                    return c
        return None

    def tree(self, sha):
        return self.trees.get(sha) or self.trees.get(sha[:8])

    def pr(self, n):
        mc = self.commit(REAL[n][2])
        if mc is None:
            return None
        ref = re.search(r"from \S+/(\S+)$", mc["message"]).group(1)
        return {"number": n, "title": None, "state": "closed", "merged": True, "merged_at": mc["date"], "merge_commit_sha": mc["sha"], "merged_by": {"login": mc["author"]},
                "html_url": "https://github.com/%s/pull/%s" % (REPO, n), "head": {"sha": mc["parents"][1], "ref": ref}, "base": {"repo": {"full_name": REPO}}, "updated_at": mc["date"]}

    def drafts(self):
        out = []
        for n, (dpr, dhead, _) in REAL.items():
            r = self.read("pr_get_%s.out" % dpr)
            p = r.get("pr") if r else None
            if p:
                out.append({"number": p["number"], "title": p["title"], "state": p["state"], "created_at": p["created_at"], "head": {"sha": p["head_sha"], "ref": p["head_ref"]}})
        return out

    def __call__(self, method, url, headers, data=None):
        path = url.split("api.github.com", 1)[1]
        for n, (dpr, dhead, msha) in REAL.items():
            if path.endswith("/pulls/%s" % n):
                p = self.pr(n)
                return (200, None, p) if p else (404, None, None)
            m = re.search(r"/commits/(\w+)/check-runs", path)
            if m and m.group(1).startswith(dhead):
                r = self.read("commit_checks_%s.out" % dhead)
                return (200, None, {"check_runs": r["check_runs"]}) if r else (404, None, None)
        m = re.search(r"/git/commits/(\w+)$", path)
        if m and self.tree(m.group(1)):
            return 200, None, {"sha": m.group(1), "tree": {"sha": self.tree(m.group(1))}}
        if "/pulls?state=closed" in path:
            return 200, None, self.drafts()
        return 404, None, None      # pulls/N/files: not in the raw reads, so files is not read (None)


def merge_lines(raw, n):
    lines, whole = hourly.Transport(raw, "tok", [REPO], "o", 3, {})._merge_read(REPO, n)
    return lines, whole


def tests_passed_item(raw, n):
    """The draft's "Tests passed" check run, exactly as the raw commit.checks file lists it, as the item Collector._check takes (None when the file is unread)."""
    dpr, dhead, _ = REAL[n]
    r, d = raw.read("commit_checks_%s.out" % dhead), raw.drafts()
    runs = [x for x in (r or {}).get("check_runs", []) if x["name"] == merge_path.COMBINED]
    dr = [x for x in d if x["number"] == dpr]
    if len(runs) != 1 or not dr:
        return None
    run = runs[0]
    return {"event": "check_run", "payload": {"sender": {"login": "github-actions[bot]"}, "check_run": {
        "status": run["status"], "conclusion": run["conclusion"], "completed_at": run["completed_at"], "name": run["name"], "id": int(run["details_url"].split("/runs/")[1].split("/")[0]),
        "html_url": run["details_url"], "head_sha": dr[0]["head"]["sha"], "app": {"slug": run["app"]}, "pull_requests": [{"number": dpr}], "check_suite": {"head_branch": dr[0]["head"]["ref"]}}}}


def replay(d, n):
    """-> (collector events of the check run, merge lines, MERGED judgment or None)."""
    raw = Raw(d)
    chk = []
    item = tests_passed_item(raw, n)
    if item:
        Collector(chk.append).ingest(item)
    lines, _ = merge_lines(raw, n)
    judged = [e for e in merge_path.engine_events(chk + lines) if e["type"] == "MERGED"]
    return chk, lines, judged[0] if judged else None


def facts_line(lines):
    return [l for l in lines if l.get("name") == "MERGE_FACTS"]


class RawReplay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.d = os.path.join(self.tmp, "raw")
        shutil.copytree(FIX, self.d)

    def damage(self, name, fn):
        p = os.path.join(self.d, name)
        with open(p, "rb") as f:
            data = f.read()
        with open(p, "wb") as f:
            f.write(fn(data))

    # ---- the raw files, unchanged ----
    def test_unchanged_files_are_the_two_real_files_sets(self):
        self.assertEqual(sorted(os.listdir(self.d)), ["commit_checks_0e3ea802.out", "commit_checks_cdaca924.out", "commit_get_0e3ea802.out", "commit_get_3c797b05.out",
                                                      "commit_get_cdaca924.out", "commit_get_d7648cf0.out", "pr_get_2510.out", "pr_get_2518.out", "trees.json"])

    def test_2507_check_run_is_one_mergify_result_with_exact_fields(self):
        chk, _, _ = replay(self.d, 2507)
        self.assertEqual(len(chk), 1)
        e = chk[0]
        self.assertEqual({k: e[k] for k in ("event_id", "source", "source_id", "name", "head_sha", "actor", "result", "check", "run_id", "stale", "pr", "queue_pr", "outside_pipeline", "ticket", "evidence")},
                         {"event_id": "github:check_run:45968696742", "source": "github", "source_id": "check_run:45968696742", "name": "MERGIFY_RESULT", "head_sha": SHAS["cdaca924"],
                          "actor": "github-actions[bot]", "result": "pass", "check": "Tests passed", "run_id": 45968696742, "stale": False, "pr": 2510, "queue_pr": None,
                          "outside_pipeline": False, "ticket": None, "evidence": e["evidence"]})
        self.assertRegex(e["evidence"], r"^https://github\.com/insyncalan/clark/actions/runs/45968696742/job/\d+$")
        self.assertRegex(e["time"], r"^2026-11-27T13:\d\d:\d\d\+04:00$")      # 09:14:26Z is 13:14:26 in Dubai

    def test_merge_lines_for_both_merges_are_exact(self):
        for n, (dpr, dhead, msha) in REAL.items():
            _, lines, _ = replay(self.d, n)
            raw = Raw(self.d)
            mc = raw.commit(msha)
            self.assertEqual([l["name"] for l in lines], ["MERGED", "MERGE_FACTS"], n)
            for l in lines:
                self.assertEqual((l["pr"], l["ticket"], l["head_sha"], l["actor"], l["evidence"], l["result"], l["outside_pipeline"], l["repo"], l["merge_sha"], l["merged_by"], l["tree"], l["files"]),
                                 (n, None, mc["parents"][1], "mergify[bot]", SHAS[msha], "pass", False, REPO, SHAS[msha], "mergify[bot]", TREES[str(n)], None), (n, l["name"]))
                self.assertEqual(l["queue"], {"pr": dpr, "head_sha": SHAS[dhead], "head_ref": l["queue"]["head_ref"], "tree": TREES[str(n)], "conclusion": "success",
                                              "run_url": None, "run_id": None}, (n, l["name"]))
                self.assertRegex(l["queue"]["head_ref"], r"^mergify/merge-queue/[0-9a-f]{10}$")
                # LIMIT: the raw commit.checks reply names a run by details_url only (no html_url, no id), so the collector's queue run_url / run_id are not read from it (None)
                self.assertEqual((l["queue"]["run_url"], l["queue"]["run_id"]), (None, None), (n, l["name"]))
            self.assertEqual(lines[0]["event_id"], "github:pr:%s:merged:%s" % (n, SHAS[msha]))
            self.assertRegex(lines[1]["event_id"], r"^github:pr:%s:merge-facts:%s:[0-9a-f]{16}$" % (n, SHAS[msha]))

    def test_the_judgment_for_both_merges_is_inside_the_pipeline_on_the_tested_sha(self):
        for n, (dpr, dhead, msha) in REAL.items():
            _, _, e = replay(self.d, n)
            self.assertEqual({k: e[k] for k in ("type", "merge_sha", "tested_sha", "outside_pipeline", "sha_mismatch")},
                             {"type": "MERGED", "merge_sha": SHAS[msha], "tested_sha": SHAS[dhead], "outside_pipeline": False, "sha_mismatch": False}, n)

    def test_replay_twice_is_the_same_lines(self):
        for n in REAL:
            a, b = replay(self.d, n), replay(self.d, n)
            self.assertEqual(a[1], b[1])
            self.assertEqual(a[0], b[0])

    def test_collector_sees_the_same_raw_check_run_twice_as_one_event(self):
        out = []
        c = Collector(out.append)
        item = tests_passed_item(Raw(self.d), 2507)
        c.ingest(item)
        c.ingest(item)
        self.assertEqual([e["name"] for e in out], ["MERGIFY_RESULT"])

    # ---- empty file ----
    def test_empty_checks_file_gives_no_conclusion_and_is_not_inside_the_pipeline(self):
        self.damage("commit_checks_cdaca924.out", lambda b: b"")
        chk, lines, e = replay(self.d, 2507)
        self.assertEqual(chk, [])
        q = facts_line(lines)[0]["queue"]
        self.assertEqual((q["pr"], q["head_sha"], q["tree"], q["conclusion"], q["run_url"], q["run_id"]), (2510, SHAS["cdaca924"], TREES["2507"], None, None, None))
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    def test_empty_draft_commit_or_pr_get_file_is_not_a_pass(self):
        # the draft pr.get is the only source of the draft: without it no queue is found, so the merge is outside the pipeline
        self.damage("pr_get_2510.out", lambda b: b"")
        chk, lines, e = replay(self.d, 2507)
        self.assertEqual(chk, [])
        self.assertIsNone(facts_line(lines)[0]["queue"])
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))
        # the other merge is untouched
        self.assertEqual(replay(self.d, 2515)[2]["tested_sha"], SHAS["0e3ea802"])

    def test_empty_merge_commit_file_means_the_pr_is_not_read_and_no_line_is_made(self):
        self.damage("commit_get_3c797b05.out", lambda b: b"")
        _, lines, e = replay(self.d, 2507)
        self.assertEqual(lines, [])
        self.assertIsNone(e)

    def test_empty_trees_json_gives_no_tree_and_no_pass(self):
        with open(os.path.join(self.d, "trees.json"), "w") as f:
            f.write("")
        _, lines, e = replay(self.d, 2507)
        for l in lines:
            self.assertEqual((l["tree"], l["queue"]["tree"], l["queue"]["conclusion"]), (None, None, "success"))
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    # ---- truncated last line ----
    def test_truncated_checks_file_is_unread_never_a_pass(self):
        for cut in (2, 40, 11000):      # 1 would only drop the final newline: still one whole line
            shutil.copy(os.path.join(FIX, "commit_checks_cdaca924.out"), os.path.join(self.d, "commit_checks_cdaca924.out"))
            self.damage("commit_checks_cdaca924.out", lambda b: b[:-cut])
            chk, lines, e = replay(self.d, 2507)
            self.assertEqual(chk, [], cut)
            self.assertIsNone(facts_line(lines)[0]["queue"]["conclusion"], cut)
            self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True), cut)

    def test_truncated_merge_commit_file_means_not_read(self):
        self.damage("commit_get_3c797b05.out", lambda b: b[:-30])
        _, lines, e = replay(self.d, 2507)
        self.assertEqual((lines, e), ([], None))

    def test_truncated_draft_pr_get_means_no_queue(self):
        self.damage("pr_get_2518.out", lambda b: b[: len(b) // 2])
        _, lines, e = replay(self.d, 2515)
        self.assertIsNone(facts_line(lines)[0]["queue"])
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    def test_truncated_trees_json_gives_no_tree(self):
        self.damage("trees.json", lambda b: b[:-60])
        _, lines, e = replay(self.d, 2507)
        self.assertEqual([l["tree"] for l in lines], [None, None])
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    # ---- duplicate line ----
    def test_doubled_line_in_a_reply_file_is_unread_not_the_same_answer_twice(self):
        for name, n in (("commit_checks_cdaca924.out", 2507), ("pr_get_2510.out", 2507), ("commit_get_3c797b05.out", 2507)):
            self.damage(name, lambda b: b + b)
            chk, lines, e = replay(self.d, n)
            if name == "commit_get_3c797b05.out":      # the merge commit is the PR itself: unread, no line, no judgment
                self.assertEqual((chk[0]["result"], lines, e), ("pass", [], None), name)
            else:
                self.assertEqual((chk, e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), ([], None, True, True), name)
            shutil.copy(os.path.join(FIX, name), os.path.join(self.d, name))

    def test_doubled_check_run_inside_the_checks_reply_is_two_runs_one_event_each_id(self):
        # one Tests passed run twice in the list is the same run id: the collector hands on ONE event (same fact twice changes nothing)
        r = rawtool.load(os.path.join(self.d, "commit_checks_cdaca924.out"))
        run = [x for x in r["check_runs"] if x["name"] == "Tests passed"][0]
        out = []
        c = Collector(out.append)
        for _ in range(2):
            c.ingest(tests_passed_item(Raw(self.d), 2507))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["result"], "pass")
        self.assertEqual(run["conclusion"], "success")

    def test_duplicate_blank_lines_around_the_one_line_are_read(self):
        self.damage("commit_checks_cdaca924.out", lambda b: b"\n\n" + b.strip() + b"\n\n\n")
        _, lines, e = replay(self.d, 2507)
        self.assertEqual(facts_line(lines)[0]["queue"]["conclusion"], "success")
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (SHAS["cdaca924"], False, False))

    # ---- wrong shape ----
    def test_a_line_of_the_wrong_shape_is_not_a_pass(self):
        shapes = {"array": b"[1, 2, 3]\n", "string": b'"done"\n', "number": b"7\n", "null": b"null\n", "empty object": b"{}\n",
                  "status failed": b'{"status": "failed", "detail": {"check_runs": []}}\n', "detail is a list": b'{"status": "done", "detail": []}\n',
                  "html": b"<html>502 Bad Gateway</html>\n"}
        for label, body in shapes.items():
            self.damage("commit_checks_cdaca924.out", lambda b: body)
            chk, lines, e = replay(self.d, 2507)
            self.assertEqual(chk, [], label)
            self.assertIsNone(facts_line(lines)[0]["queue"]["conclusion"], label)
            self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True), label)

    def test_checks_reply_without_a_tests_passed_run_is_not_a_pass(self):
        r = {"status": "done", "detail": {"sha": SHAS["cdaca924"], "check_runs": [{"name": "Scan", "status": "completed", "conclusion": "success", "completed_at": "2026-11-27T09:15:12Z", "app": "github-actions", "details_url": "x"}]}}
        self.damage("commit_checks_cdaca924.out", lambda b: (json.dumps(r) + "\n").encode())
        chk, lines, e = replay(self.d, 2507)
        self.assertEqual(chk, [])
        self.assertIsNone(facts_line(lines)[0]["queue"]["conclusion"])
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    def test_tests_passed_run_still_going_has_no_conclusion(self):
        r = rawtool.load(os.path.join(self.d, "commit_checks_cdaca924.out"))
        for x in r["check_runs"]:
            if x["name"] == "Tests passed":
                x["status"], x["conclusion"] = "in_progress", None
        self.damage("commit_checks_cdaca924.out", lambda b: (json.dumps({"status": "done", "detail": r}) + "\n").encode())
        _, lines, e = replay(self.d, 2507)
        self.assertIsNone(facts_line(lines)[0]["queue"]["conclusion"])
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    def test_tests_passed_failure_is_a_fail_and_not_inside_the_pipeline(self):
        r = rawtool.load(os.path.join(self.d, "commit_checks_cdaca924.out"))
        for x in r["check_runs"]:
            if x["name"] == "Tests passed":
                x["conclusion"] = "failure"
        self.damage("commit_checks_cdaca924.out", lambda b: (json.dumps({"status": "done", "detail": r}) + "\n").encode())
        chk, lines, e = replay(self.d, 2507)
        self.assertEqual([(x["name"], x["result"]) for x in chk], [("MERGIFY_RESULT", "fail")])
        self.assertEqual(facts_line(lines)[0]["queue"]["conclusion"], "failure")
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))

    def test_a_tree_that_is_not_a_sha_is_not_read(self):
        with open(os.path.join(self.d, "trees.json"), "w") as f:
            json.dump({"trees": {"cdaca924": "not-a-sha", "3c797b05": 7, "0e3ea802": "334c4f9bb453575174833b12482e80d38cde7c86", "d7648cf0": "334c4f9bb453575174833b12482e80d38cde7c86"}}, f)
        _, lines, e = replay(self.d, 2507)
        for l in lines:
            self.assertEqual((l["tree"], l["queue"]["tree"]), (None, None))
        self.assertEqual((e["tested_sha"], e["outside_pipeline"], e["sha_mismatch"]), (None, True, True))
        self.assertEqual(replay(self.d, 2515)[2]["tested_sha"], SHAS["0e3ea802"])

    def test_a_damaged_file_of_one_merge_does_not_touch_the_other(self):
        self.damage("commit_checks_cdaca924.out", lambda b: b"")
        base = replay(FIX, 2515)
        self.assertEqual(replay(self.d, 2515)[1:], base[1:])

    # ---- gaps found by mutation (collector code the raw files reach) ----
    def raw_run(self, name):
        """one check run of the raw draft head reply, as a collector item (head and branch of the draft)."""
        r = rawtool.load(os.path.join(self.d, "commit_checks_cdaca924.out"))
        run = [x for x in r["check_runs"] if x["name"] == name][0]
        return {"event": "check_run", "payload": {"check_run": {
            "status": run["status"], "conclusion": run["conclusion"], "completed_at": run["completed_at"], "name": run["name"], "id": int(run["details_url"].split("/runs/")[1].split("/")[0]),
            "html_url": run["details_url"], "head_sha": SHAS["cdaca924"], "app": {"slug": run["app"]}, "pull_requests": [], "check_suite": {"head_branch": "feature/x"}}}}

    def test_raw_skipped_runs_are_not_checked_not_pass(self):
        r = rawtool.load(os.path.join(self.d, "commit_checks_cdaca924.out"))
        got = {}
        for x in r["check_runs"]:
            if x["conclusion"] in ("skipped", "success", "failure"):
                out = []
                Collector(out.append).ingest(self.raw_run(x["name"]))
                got.setdefault(x["conclusion"], set()).update(e["result"] for e in out)
        self.assertEqual(got, {"success": {"pass"}, "skipped": {"not checked"}, "failure": {"fail"}})

    def test_older_raw_run_of_the_same_check_is_stale_and_never_replaces_the_newer(self):
        out = []
        c = Collector(out.append)
        new = self.raw_run("Tests passed")
        old = json.loads(json.dumps(new))
        cr = old["payload"]["check_run"]
        cr["id"], cr["completed_at"], cr["conclusion"] = cr["id"] - 1, "2026-11-27T09:00:00Z", "failure"
        c.ingest(new)
        c.ingest(old)
        self.assertEqual([(e["run_id"], e["result"], e["stale"]) for e in out], [(45968696742, "pass", False), (45968696741, "fail", True)])
        self.assertEqual(c.current_checks(SHAS["cdaca924"]), {"Tests passed": {"run_id": 45968696742, "result": "pass", "finished_at": "2026-11-27T13:14:26+04:00", "finished_utc": "2026-11-27T09:14:26Z"}})

    def test_later_skipped_raw_run_never_replaces_a_pass(self):
        c = Collector(lambda e: None)
        c.ingest(self.raw_run("Tests passed"))
        skipped = json.loads(json.dumps(self.raw_run("Tests passed")))
        cr = skipped["payload"]["check_run"]
        cr["id"], cr["completed_at"], cr["conclusion"] = cr["id"] + 1, "2026-11-27T09:20:00Z", "skipped"
        c.ingest(skipped)
        self.assertEqual(c.current_checks(SHAS["cdaca924"])["Tests passed"]["result"], "pass")
        self.assertEqual(c.current_checks(SHAS["cdaca924"])["Tests passed"]["run_id"], 45968696742)

    def test_merged_line_alone_when_the_read_gave_nothing_more(self):
        pr = Raw(self.d).pr(2507)
        pr.pop("merged_by")
        out = []
        Collector(out.append, merge_facts=True).ingest(rest_pr_item(pr))
        self.assertEqual([e["name"] for e in out], ["MERGED"])
        self.assertEqual((out[0]["tree"], out[0]["files"], out[0]["queue"], out[0]["merged_by"], out[0]["actor"]), (None, None, None, None, None))

    def test_merge_sha8_is_not_a_merge_sha(self):
        pr = dict(Raw(self.d).pr(2507), merge_commit_sha="3c797b05")
        out = []
        Collector(out.append).ingest(rest_pr_item(pr))
        self.assertEqual((out[0]["merge_sha"], out[0]["evidence"]), (None, "3c797b05"))

    def test_the_merger_named_by_the_pr_is_the_actor_not_the_sender(self):
        pr = Raw(self.d).pr(2507)
        item = rest_pr_item(pr)
        item["payload"]["sender"] = {"login": "someone"}
        out = []
        Collector(out.append).ingest(item)
        self.assertEqual((out[0]["actor"], out[0]["outside_pipeline"]), ("mergify[bot]", False))

    def test_merged_time_is_the_merge_commit_date_in_dubai_not_a_later_update(self):
        pr = dict(Raw(self.d).pr(2507), updated_at="2026-11-27T10:00:00Z")
        out = []
        Collector(out.append).ingest(rest_pr_item(pr))
        self.assertEqual(out[0]["time"], "2026-11-27T13:14:51+04:00")      # commit date 09:14:51Z


if __name__ == "__main__":
    unittest.main()
