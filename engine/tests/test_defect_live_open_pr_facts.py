"""Defect (17-12): feed_events._live_open (the live cron path) handed events to the Collector without add_pr_facts, so an opened PR had no draft flag: PR_OPENED only, never READY_FOR_QA. Now the same wrap as _apply_open. Fakes only, no network."""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import feed_events as fe  # noqa: E402
from test_w9_4b_poller import ev  # noqa: E402

REPO = "insyncalan/bifrost-2.0"
H = "%040x" % 9


class Stop(Exception):
    pass


def opened(n):
    return ev(23858799554 + n, "PullRequestEvent", {"action": "opened", "pull_request": {"number": n, "head": {"sha": H, "ref": "row-2376"}, "base": {"ref": "main"}}}, who="builder", repo=REPO)


class LiveOpen(unittest.TestCase):
    def names_for(self, draft):
        calls, got = [], []

        def send(op, repo, target, payload, requester, key, why, wait=None):
            calls.append(op)
            return {"status": "done", "detail": {"pr": {"draft": draft, "updated_at": "2026-12-17T16:36:58Z", "title": "Row 2376"}}}

        def fetch(repo, etag, page, per=None):
            return {"status": 200, "etag": "e", "poll_interval": 60, "items": [opened(1390)], "next_page": None}

        def spy(kvl, events, intake=False, plan_repo=None):
            got.extend(events)
            raise Stop()
        real = fe.run_kv
        fe.run_kv = spy
        try:
            a = types.SimpleNamespace(repo=REPO, plan_repo="insyncalan/clark-plan", requester="feed-intake", reset_cursor=None, state_file=None, max_creates=20, board_items=None)
            try:
                fe._live_open(a, lambda *x: None, fetch, send, lambda: 1765000000, None, {"seen": []}, {"min_number": 1}, None)
            except Stop:
                pass
        finally:
            fe.run_kv = real
        return [e["name"] for e in got], calls

    def test_an_opened_ready_pr_gives_ready_for_qa(self):
        names, calls = self.names_for(False)
        self.assertEqual((names, calls), (["PR_OPENED", "READY_FOR_QA"], ["pr.get"]))

    def test_an_opened_draft_pr_gives_pr_opened_only(self):
        names, calls = self.names_for(True)
        self.assertEqual((names, calls), (["PR_OPENED"], ["pr.get"]))


if __name__ == "__main__":
    unittest.main()
