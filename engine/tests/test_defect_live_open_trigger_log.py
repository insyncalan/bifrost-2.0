"""Defect (17-12): feed_events._live_open counted a READY_FOR_QA trigger and threw it away; only _apply_open wrote the run-log line, so feed-runs.jsonl got nothing for exit_facts. Now the same line, same keys, only when --run-log is given. Fakes only, no network."""
import json
import os
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import feed_events as fe  # noqa: E402
from test_w9_4b_poller import ev  # noqa: E402

REPO = "insyncalan/bifrost-2.0"
H = "%040x" % 9


def opened(n):
    return ev(23858799554 + n, "PullRequestEvent", {"action": "opened", "pull_request": {"number": n, "head": {"sha": H, "ref": "row-2376"}, "base": {"ref": "main"}}}, who="builder", repo=REPO)


def commented(n):      # an event that maps to no trigger
    return ev(23858799900 + n, "IssueCommentEvent", {"action": "created", "issue": {"number": n}, "comment": {"body": "hi"}}, who="builder", repo=REPO)


class LiveOpenTriggerLog(unittest.TestCase):
    def run_live(self, item, draft=False, with_log=True):
        d = tempfile.mkdtemp()
        log = os.path.join(d, "feed-runs.jsonl")

        def send(op, repo, target, payload, requester, key, why, wait=None):
            return {"status": "done", "detail": {"pr": {"draft": draft, "updated_at": "2026-12-17T16:36:58Z", "title": "Row 2376"}}}

        def fetch(repo, etag, page, per=None):
            return {"status": 200, "etag": "e", "poll_interval": 60, "items": [item], "next_page": None}

        def fake_run_kv(kvl, events, intake=False, plan_repo=None):
            return {"not_checked": [], "creates": [], "exists": [], "closed_by_hand": [], "unread_hit": False}
        real = fe.run_kv
        fe.run_kv = fake_run_kv
        try:
            a = types.SimpleNamespace(state_file=os.path.join(d, "s.json"), merge_events=None, closed_log=None, repo=REPO, plan_repo="insyncalan/clark-plan", requester="feed-intake", reset_cursor=None, max_creates=20, board_items=None)
            if with_log:
                a.run_log = log
            rc = fe._live_open(a, lambda *x: None, fetch, send, lambda: 1765000000, types.SimpleNamespace(failed_lines=lambda: [], guard=None), {"seen": []}, {"min_number": 1}, None)
        finally:
            fe.run_kv = real
        return rc, d, log

    def test_an_opened_ready_pr_writes_a_ready_for_qa_line_with_the_run_log_keys(self):
        rc, d, log = self.run_live(opened(1390))
        self.assertEqual(rc, 0)
        lines = [json.loads(x) for x in open(log).read().splitlines()]
        self.assertEqual(len(lines), 1)
        line = lines[0]
        self.assertEqual(sorted(line), ["poll", "trigger", "trigger_log", "ts"])
        self.assertEqual(line["trigger"], {"READY_FOR_QA": 1})
        self.assertEqual(line["ts"], 1765000000)
        self.assertEqual(len(line["trigger_log"]), 1)
        t = line["trigger_log"][0]
        self.assertEqual(sorted(t), sorted(fe.RUN_LOG_KEYS))
        self.assertEqual((t["name"], t["head_sha"]), ("READY_FOR_QA", H))
        self.assertEqual(oct(os.stat(log).st_mode & 0o777), "0o600")

    def test_a_draft_pr_is_no_trigger_and_writes_nothing(self):
        rc, d, log = self.run_live(opened(1390), draft=True)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(log))

    def test_no_run_log_path_writes_no_file_and_raises_nothing(self):
        rc, d, log = self.run_live(opened(1390), with_log=False)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(log))
        self.assertEqual(sorted(os.listdir(d)), ["s.json"])

    def test_a_non_trigger_event_writes_nothing(self):
        rc, d, log = self.run_live(commented(5))
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(log))


if __name__ == "__main__":
    unittest.main()
