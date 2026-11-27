"""P9a: the hourly script reads what a merge changed (tree, files, merger, the merge queue's draft) and hands the merge on as ledger events.
Fixtures only: a stub http (GET answers by url), a temp ledger; no network, no token. The GitHub answer shapes are from the API docs, not from a real answer.
Run: cd engine && python3 -m unittest tests.test_p9a_merge_facts_wire"""
import json
import os
import tempfile
import time
import unittest

from bifrost import dume, hourly, merged

NOW = 1_795_780_000
M, H, T, TREE, TREE_T = "a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40
BOT = "mergify[bot]"
REPO = "o/clark"


def z(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def pr_body(n=7, by=BOT, title="Row 12: the thing", ref="row-12"):
    return {"number": n, "title": title, "state": "closed", "merged": True, "merged_at": z(NOW - 600), "merge_commit_sha": M, "html_url": "https://github.com/o/clark/pull/%s" % n,
            "head": {"sha": H, "ref": ref}, "base": {"repo": {"full_name": REPO}}, "merged_by": {"login": by}, "user": {"login": "dev"}}


def draft(n, of, head=T, created=NOW - 1200, ref="mergify/merge-queue/abc"):
    return {"number": n, "title": "merge queue: checking #%s on main (3a41155)" % of, "state": "closed", "created_at": z(created), "head": {"sha": head, "ref": ref}}


def run(conclusion="success", rid=991, done=NOW - 700, name="Tests passed"):
    return {"id": rid, "name": name, "status": "completed", "conclusion": conclusion, "completed_at": z(done), "html_url": "https://github.com/o/clark/actions/runs/%s" % rid}


class Http:
    """http(method, url, headers, data) -> (status, etag, body). `merge_event`: the Events API holds one PullRequestEvent of the merge of PR 7."""
    def __init__(self, by=BOT, files=None, fail=(), merge_event=True, drafts=None, runs=None):
        self.calls, self.fail, self.by, self.merge_event = [], list(fail), by, merge_event
        self.files = ["engine/a.py", "docs/b.md"] if files is None else files
        self.drafts = [draft(9001, 7)] if drafts is None else drafts
        self.runs = [run()] if runs is None else runs

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url))
        path = url.split("api.github.com", 1)[1]
        if any(f in path for f in self.fail):
            return 500, None, None
        if path.endswith("/graphql"):
            return 200, None, {"data": {"user": {"projectV2": {"items": {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}}}}}
        if "/events?" in path:
            if not self.merge_event or "/o/clark/" not in path or not path.endswith("page=1"):
                return 200, None, []
            slim = {k: v for k, v in pr_body(by=self.by).items() if k != "merged_by"}      # the Events API does not say who merged
            return 200, None, [{"id": "55", "type": "PullRequestEvent", "created_at": z(NOW - 600), "actor": {"login": self.by}, "payload": {"action": "closed", "number": 7, "pull_request": slim}}]
        if "/pulls/7/files?" in path:
            page = int(path.split("&page=")[1])
            return 200, None, [{"filename": f} for f in self.files[(page - 1) * 100:page * 100]]
        if path.endswith("/pulls/7"):
            return 200, None, pr_body(by=self.by)
        if "/pulls?state=closed" in path:
            return 200, None, self.drafts
        if "/pulls?state=open" in path:
            return 200, None, []
        if path.endswith("/git/commits/" + M):
            return 200, None, {"sha": M, "tree": {"sha": TREE}}
        if path.endswith("/git/commits/" + T):
            return 200, None, {"sha": T, "tree": {"sha": TREE_T}}
        if "/commits/%s/check-runs" % T in path:
            return 200, None, {"total_count": len(self.runs), "check_runs": self.runs}
        return 404, None, None


def transport(http, state=None, now=NOW):
    return hourly.Transport(http, "tok", [REPO], "o", 3, {} if state is None else state, now=lambda: now)


def by_kind(facts, kind):
    return [f for f in facts if isinstance(f.get("event"), dict) and f["event"].get("kind") == kind]


class TheTransportRead(unittest.TestCase):
    def test_a_merge_in_the_events_is_handed_on_as_two_ledger_events_with_what_was_read(self):
        http = Http(files=["f%03d.py" % i for i in range(150)])
        facts = transport(http).github_facts(NOW - 3600)
        m, mf = by_kind(facts, "MERGED"), by_kind(facts, "MERGE_FACTS")
        self.assertEqual((len(m), len(mf)), (1, 1), facts)
        self.assertEqual((m[0]["ticket"], m[0]["event"]["pr"], m[0]["event"]["merge_sha"], m[0]["event"]["repo"], m[0]["actor"]), ("12", 7, M, REPO, BOT))
        e = mf[0]["event"]
        self.assertEqual((e["tree"], e["merged_by"], len(e["files"]), e["files"][0], e["files"][-1]), (TREE, BOT, 150, "f000.py", "f149.py"))
        self.assertEqual(e["queue"], {"pr": 9001, "head_sha": T, "head_ref": "mergify/merge-queue/abc", "tree": TREE_T, "conclusion": "success",
                                      "run_url": "https://github.com/o/clark/actions/runs/991", "run_id": 991})
        self.assertEqual({c[0] for c in http.calls}, {"GET"})            # the merge reads are reads
        for env in m + mf:
            self.assertEqual(dume.problems(env, numbered=False), [], env)

    def test_a_merge_by_a_person_reads_no_queue_and_is_whole_without_one(self):
        http, state = Http(by="a-person"), {}
        facts = transport(http, state).github_facts(NOW - 3600)
        e = by_kind(facts, "MERGE_FACTS")[0]["event"]
        self.assertEqual((e["merged_by"], e["queue"], e["tree"], e["files"]), ("a-person", None, TREE, ["engine/a.py", "docs/b.md"]))
        self.assertFalse([c for c in http.calls if "state=closed" in c[1] or "check-runs" in c[1]])
        self.assertEqual(state.get("merges"), {})

    def test_a_files_read_that_failed_is_null_and_the_merge_is_read_again_the_next_hour(self):
        state = {}
        first = transport(Http(fail=["/pulls/7/files"]), state).github_facts(NOW - 3600)
        e1 = by_kind(first, "MERGE_FACTS")[0]["event"]
        self.assertEqual((e1["files"], e1["tree"]), (None, TREE))                          # not read is null, never []
        self.assertEqual(list(state["merges"]), [REPO + "#7"])
        later = transport(Http(merge_event=False), state, NOW + 3600).github_facts(NOW)                   # the next hour: the event is out of the window, the merge is still owed
        e2 = by_kind(later, "MERGE_FACTS")[0]["event"]
        self.assertEqual(e2["files"], ["engine/a.py", "docs/b.md"])
        self.assertNotEqual(by_kind(first, "MERGE_FACTS")[0]["source_id"], by_kind(later, "MERGE_FACTS")[0]["source_id"])      # a fuller read is a new event
        self.assertEqual(by_kind(first, "MERGED")[0], by_kind(later, "MERGED")[0])           # the merge itself is the same event, same content
        self.assertEqual(state["merges"], {})
        self.assertEqual(by_kind(transport(Http(merge_event=False), state, NOW + 7200).github_facts(NOW + 3600), "MERGE_FACTS"), [])

    def test_a_list_of_3000_files_is_not_known_to_be_whole_and_a_merge_never_read_whole_is_dropped_after_a_day(self):
        state, http = {}, Http(files=["f%04d" % i for i in range(3000)])
        e = by_kind(transport(http, state).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]
        self.assertEqual((e["files"], e["tree"]), (None, TREE))
        self.assertIn(REPO + "#7", state["merges"])
        big = lambda: Http(files=["f%04d" % i for i in range(3000)], merge_event=False)
        transport(big(), state, NOW + (hourly.MERGE_RETRY_HOURS - 1) * 3600).github_facts(0)      # the clock counts, not `since` (0 = the read after an outage)
        self.assertIn(REPO + "#7", state["merges"])
        transport(big(), state, NOW + hourly.MERGE_RETRY_HOURS * 3600).github_facts(0)
        self.assertEqual(state["merges"], {})

    def test_after_an_outage_since_0_an_owed_merge_keeps_its_day_of_retries(self):
        state = {}
        transport(Http(fail=["/pulls/7/files"]), state).github_facts(0)
        self.assertEqual(state["merges"], {REPO + "#7": NOW // 3600})
        transport(Http(fail=["/pulls/7/files"], merge_event=False), state, NOW + 3600).github_facts(NOW)
        self.assertEqual(state["merges"], {REPO + "#7": NOW // 3600})                        # read again and still owed: one retry is not the end

    def test_a_damaged_list_of_owed_merges_is_dropped_and_the_hour_runs(self):
        for bad in ({"garbage": 1}, ["x"], None, {REPO + "#" + "9" * 5000: 1}, {"other/repo#7": 1}, {REPO + "#7": "soon"}, {REPO + "#0": 1}, {5: 1}):
            state = {"merges": bad}
            facts = transport(Http(merge_event=False), state).github_facts(NOW - 3600)
            self.assertEqual((facts, state["merges"]), ([], {}), bad)

    def test_an_answer_of_an_unforeseen_shape_leaves_the_merge_unread_and_never_stops_the_hour(self):
        class Odd(Http):
            def __init__(self, change, **k):
                super().__init__(**k)
                self.change = change

            def __call__(self, method, url, headers, data=None):
                st, etag, body = super().__call__(method, url, headers, data)
                return st, etag, self.change(url, body)
        odd_pr = lambda key, v: (lambda url, body: dict(body, **{key: v}) if url.endswith("/pulls/7") else body)
        for change in (odd_pr("title", 5), odd_pr("merged_at", "garbage"), odd_pr("head", None), odd_pr("merged_by", "x")):
            facts = transport(Odd(change), {}).github_facts(NOW - 3600)
            self.assertEqual(len(by_kind(facts, "MERGED")), 1, facts)                         # the merge the event named is still handed on
        for change in (lambda url, body: [None, "x", 5, {"title": 7, "head": {"ref": "mergify/merge-queue/a"}}] if "state=closed" in url else body,
                       lambda url, body: {"check_runs": [None, 5, {"name": "Tests passed", "status": "completed", "completed_at": 5}]} if "check-runs" in url else body):
            state = {}
            facts = transport(Odd(change), state).github_facts(NOW - 3600)
            self.assertEqual(len(by_kind(facts, "MERGED")), 1, facts)
            self.assertIsNone((by_kind(facts, "MERGE_FACTS")[0]["event"]["queue"] or {}).get("conclusion"))      # a run not read is never "success"
            self.assertIn(REPO + "#7", state["merges"])

    def test_a_run_still_going_after_a_finished_one_is_no_conclusion_yet(self):
        state, runs = {}, [run("success", 1, NOW - 900), dict(run("success", 2), status="in_progress", completed_at=None, conclusion=None)]
        q = by_kind(transport(Http(runs=runs), state).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]["queue"]
        self.assertEqual((q["conclusion"], q["run_id"]), (None, None))
        self.assertIn(REPO + "#7", state["merges"])

    def test_a_tree_that_was_not_read_is_null_and_owed(self):
        state = {}
        e = by_kind(transport(Http(fail=["/git/commits/" + M]), state).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]
        self.assertEqual((e["tree"], e["files"]), (None, ["engine/a.py", "docs/b.md"]))
        self.assertIn(REPO + "#7", state["merges"])

    def test_the_merge_lines_stand_where_the_merge_stood_and_an_owed_one_comes_after(self):
        tr = transport(Http(merge_event=False), {"merges": {REPO + "#7": NOW // 3600}})
        raw = lambda name, **f: dict({"name": name, "source": "github", "source_id": name.lower()}, **f)
        out = tr._merges([raw("READY_FOR_QA"), raw("MERGED", pr=8, repo=REPO, ticket="13", time="27-11-2026 13:00", merge_sha=M, head_sha=H, actor="x"), raw("PR_REVERTED")])
        self.assertEqual([f.get("name") or f["event"]["kind"] for f in out], ["READY_FOR_QA", "MERGED", "PR_REVERTED", "MERGED", "MERGE_FACTS"])
        self.assertEqual([f["pr"] if "pr" in f else f["event"]["pr"] for f in out if f.get("name") == "MERGED" or "event" in f], [8, 7, 7])      # PR 8 could not be read: the event's line stands

    def test_the_draft_is_the_newest_merge_queue_pr_that_names_this_pr(self):
        drafts = [draft(9001, 7, head="1" * 40, created=NOW - 5000), draft(9003, 7, created=NOW - 1200), draft(9002, 8, head="2" * 40, created=NOW - 100),
                  draft(9004, 7, head="3" * 40, created=NOW - 50, ref="row-7-looks-like-a-draft")]
        q = by_kind(transport(Http(drafts=drafts)).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]["queue"]
        self.assertEqual((q["pr"], q["head_sha"], q["tree"]), (9003, T, TREE_T))

    def test_only_a_finished_run_named_tests_passed_gives_the_conclusion_the_newest_one(self):
        runs = [run("success", 1, NOW - 900), run("failure", 2, NOW - 700), run("success", 3, NOW - 600, name="Summary")]
        q = by_kind(transport(Http(runs=runs)).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]["queue"]
        self.assertEqual((q["conclusion"], q["run_id"]), ("failure", 2))
        state = {}
        q = by_kind(transport(Http(runs=[]), state).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]["queue"]
        self.assertEqual((q["conclusion"], q["run_id"], q["run_url"], q["tree"]), (None, None, None, TREE_T))     # no run read: null, never "success"
        self.assertIn(REPO + "#7", state["merges"])
        state = {}
        e = by_kind(transport(Http(drafts=[]), state).github_facts(NOW - 3600), "MERGE_FACTS")[0]["event"]
        self.assertEqual(e["queue"], None)                                                   # no draft found: the queue was not read
        self.assertIn(REPO + "#7", state["merges"])

    def test_a_pr_that_cannot_be_read_still_hands_on_the_merge_the_event_named_and_is_owed(self):
        state = {}
        facts = transport(Http(fail=["/pulls/7"]), state).github_facts(NOW - 3600)
        m = by_kind(facts, "MERGED")
        self.assertEqual((len(m), m[0]["event"]["merge_sha"], by_kind(facts, "MERGE_FACTS")), (1, M, []))
        self.assertIn(REPO + "#7", state["merges"])


class TheHourlyRun(unittest.TestCase):
    def test_after_one_hourly_run_the_merge_is_read_back_from_the_ledger_by_pr_number(self):
        with tempfile.TemporaryDirectory() as d:
            p = {k: os.path.join(d, k) for k in ("ledger", "drift", "shadow", "state")}
            args = ["--ledger", p["ledger"], "--drift-log", p["drift"], "--shadow", p["shadow"], "--state", p["state"], "--repos", REPO, "--owner", "o"]
            self.assertEqual(hourly.main(args, http=Http(), env={"BIFROST_GH_TOKEN": "tok"}, now=lambda: NOW), 0)
            gw = dume.Gateway(p["ledger"], now=lambda: NOW)
            try:
                took = gw.replay()
            finally:
                gw.close()
            self.assertEqual((took["applied"], took["rejected"]), (2, 0), took)
            row = merged.rows(p["ledger"])["7"]
            self.assertEqual((row["row"], row["merge_sha"], row["tree"], row["files"], row["merged_by"], row["queue"]["tree"], row["queue"]["conclusion"]),
                             ("12", M, TREE, ["engine/a.py", "docs/b.md"], BOT, TREE_T, "success"))
            self.assertEqual(json.load(open(p["state"]))["merges"], {})
            self.assertEqual(hourly.main(args, http=Http(), env={"BIFROST_GH_TOKEN": "tok"}, now=lambda: NOW + 60), 0)      # the same hour again: nothing twice
            gw = dume.Gateway(p["ledger"], now=lambda: NOW + 60)
            try:
                again = gw.replay()
            finally:
                gw.close()
            self.assertEqual((again["applied"], again["rejected"]), (0, 0), again)


if __name__ == "__main__":
    unittest.main()
