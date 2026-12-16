"""W9-4e: the event feed (poller -> Collector -> envelope -> inbox -> ledger) on a fake events.list. A recorded stream gives the expected ledger; the same stream twice changes nothing; a crash between any two steps
changes nothing in the end; the counters name what was not sent; one run at a time."""
import contextlib
import fcntl
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import db, feed, ledger  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402
import feed_events  # noqa: E402

PLAN = "org/plan"
H, M = "%040x" % 7, "%040x" % 8
S0 = {"last_id": 0, "etag": None}      # a state that has been primed at the start: every event is new


def ev(i, kind, payload, who="lead", at="2026-11-28T08:00:00Z"):
    return {"id": str(i), "type": kind, "created_at": at, "actor": {"login": who}, "repo": {"name": PLAN}, "payload": payload}


def pr(**more):
    return dict(number=11, title="row 7", head={"sha": H, "ref": "row-7"}, user={"login": "insyncalan"}, html_url="https://x/pull/11", updated_at="2026-11-28T09:00:00Z", **more)


EVENTS = [      # newest first, as the Events API gives them
    ev(105, "PushEvent", {"ref": "refs/tags/v1", "before": "0" * 40, "head": H}, who="human"),
    ev(104, "PullRequestEvent", {"action": "closed", "pull_request": pr(merged=True, merged_by={"login": "mergify[bot]"}, merge_commit_sha=M, merged_at="2026-11-28T10:00:00Z")}, who="mergify[bot]"),
    ev(103, "PushEvent", {"ref": "refs/heads/row-7", "before": "1" * 40, "head": H}, who="insyncalan"),
    ev(102, "PullRequestEvent", {"action": "ready_for_review", "pull_request": pr()}, who="builder"),
    ev(101, "IssuesEvent", {"action": "opened", "issue": {"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z"}}),
]


class Fake:
    def __init__(self, events, etag="e1"):
        self.events, self.etag, self.calls = events, etag, 0

    def __call__(self, repo, etag, page):
        self.calls += 1
        if etag == self.etag:
            return {"status": 304, "etag": etag, "poll_interval": 60, "items": [], "next_page": None}
        return {"status": 200, "etag": self.etag, "poll_interval": 60, "items": self.events if page == 1 else [], "next_page": None}


if __name__ == "__main__":
    unittest.main()
