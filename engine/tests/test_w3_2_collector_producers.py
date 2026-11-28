"""W3-2: a recorded GitHub stream goes into the collector and the events it hands on equal the expected events; the same stream twice gives the same ids."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost.collector import Collector  # noqa: E402

PLAN = "org/plan"
A, B, M1, M2, M3, R1, T = ("%040x" % n for n in (1, 2, 3, 4, 5, 6, 7))


def pr(n, head, branch, title="t", **more):
    return dict(number=n, title=title, head=dict(sha=head, ref=branch), html_url="https://x/pull/%d" % n, **more)


STREAM = [
    {"event": "issues", "payload": {"action": "opened", "repository": {"full_name": PLAN}, "sender": {"login": "lead"},
                                    "issue": {"number": 7, "title": "Row 7", "body": "b", "labels": [], "created_at": "2026-11-28T08:00:00Z"}}},
    {"event": "pull_request", "payload": {"action": "ready_for_review", "sender": {"login": "builder"},
                                          "pull_request": pr(11, A, "row-7-x", ready_for_review_at="2026-11-28T09:00:00Z")}},
    {"event": "check_run", "payload": {"sender": {"login": "github-actions[bot]"}, "check_run": {
        "id": 501, "name": "Tests", "status": "completed", "conclusion": "success", "head_sha": A, "completed_at": "2026-11-28T09:30:00Z",
        "pull_requests": [{"number": 11}], "html_url": "https://x/run/501"}}},
    {"event": "push", "payload": {"ref": "refs/heads/row-7-x", "before": A, "after": B, "forced": True, "sender": {"login": "builder"},
                                  "repository": {"pushed_at": 1795000000}}},
    {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "mergify[bot]"}, "pull_request": pr(
        11, B, "row-7-x", merged=True, merged_by={"login": "mergify[bot]"}, merge_commit_sha=M1, merged_at="2026-11-28T10:00:00Z")}},
    {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "human"}, "pull_request": pr(
        12, A, "feature-y", title="Revert x", body="Reverts #11", merged=True, merged_by={"login": "human"}, merge_commit_sha=M2, merged_at="2026-11-28T11:00:00Z")}},
    {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "human"}, "pull_request": pr(
        13, A, "row-9-z", merged=True, merged_by={"login": "human"}, merge_commit_sha=M3, merged_at="2026-11-28T12:00:00Z")}},
    {"event": "push", "payload": {"ref": "refs/tags/v1", "after": T, "sender": {"login": "human"}, "repository": {"pushed_at": 1795000100}}},
    {"event": "release", "payload": {"action": "published", "sender": {"login": "github-actions[bot]"}, "release": {
        "id": 9, "tag_name": "v1", "target_commitish": T, "published_at": "2026-11-28T13:00:00Z", "assets": []}}},
]

EXPECTED = [  # (event_id, name, ticket, actor, outside_pipeline)
    ("github:issue:7:opened", "TICKET_CREATED", "7", "lead", False),
    ("github:pr:11:ready_for_review:%s:2026-11-28T13:00:00+04:00" % A, "READY_FOR_QA", "7", "builder", False),
    ("github:check_run:501", "CI_RESULT", "7", "github-actions[bot]", False),
    ("github:push:refs/heads/row-7-x:%s" % B, "HEAD_CHANGED", "7", "builder", True),
    ("github:pr:11:merged:%s" % M1, "MERGED", "7", "mergify[bot]", False),
    ("github:pr:12:merged:%s" % M2, "PR_REVERTED", "7", "human", True),
    ("github:pr:13:merged:%s" % M3, "MERGED", "9", "human", True),
    ("github:tag:v1:%s" % T, "TAG_CREATED", None, "human", True),
    ("github:release:v1:9", "RELEASE_PUBLISHED", None, "github-actions[bot]", False),
]


def run(stream, c=None):
    out = []
    c = c or Collector(out.append, plan_repo=PLAN)
    c.emit = out.append
    for item in stream:
        c.ingest(item)
    return out, c


def key(e):
    return (e["event_id"], e["name"], e["ticket"], e["actor"], e["outside_pipeline"])


class CollectorProducers(unittest.TestCase):
    def test_stream_gives_the_expected_events(self):
        out, _ = run(STREAM)
        self.assertEqual([key(e) for e in out], EXPECTED)

    def test_same_stream_twice_gives_the_same_ids(self):
        out, c = run(STREAM)
        again, _ = run(STREAM, c)
        self.assertEqual(again, [])      # the same facts add nothing
        fresh, _ = run(STREAM)
        self.assertEqual([e["event_id"] for e in fresh], [e["event_id"] for e in out])

    def test_malformed_items_are_skipped_and_listed(self):
        bad = [{"event": "pull_request", "delivery": "d1", "payload": ["x"]}, {"event": "check_run", "delivery": "d2", "payload": {"check_run": "x"}}, None, "x"]
        out, c = run(bad + STREAM)
        self.assertEqual([key(e) for e in out], EXPECTED)
        self.assertEqual(len(c.skipped), 4)

    def test_revert_links_to_its_row_and_hand_merge_is_flagged(self):
        out, _ = run(STREAM)
        rev = next(e for e in out if e["name"] == "PR_REVERTED")
        self.assertEqual((rev["ticket"], rev["reverted_pr"], rev["revert_pr"]), ("7", 11, 12))
        hand = next(e for e in out if e["name"] == "MERGED" and e["pr"] == 13)
        self.assertTrue(hand["outside_pipeline"])


if __name__ == "__main__":
    unittest.main()
