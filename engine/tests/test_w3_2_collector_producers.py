"""W3-2: a recorded GitHub stream goes into the collector and the events it hands on are the expected ones; the collector only returns events."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost.collector import Collector  # noqa: E402

PLAN = "org/plan"
A, B, M1, M2, M3, T = ("%040x" % n for n in (1, 2, 3, 4, 5, 6))


def pr(n, head, branch, title="t", **more):
    return dict(number=n, title=title, head=dict(sha=head, ref=branch), user={"login": "insyncalan"}, html_url="https://x/pull/%d" % n, updated_at="2026-11-28T09:00:00Z", **more)


def merged(n, head, branch, by, sha, **more):
    return {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": by}, "pull_request": pr(
        n, head, branch, merged=True, merged_by={"login": by}, merge_commit_sha=sha, merged_at="2026-11-28T10:00:00Z", **more)}}


STREAM = [
    {"event": "issues", "payload": {"action": "opened", "repository": {"full_name": PLAN}, "sender": {"login": "lead"},
                                    "issue": {"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z"}}},
    {"event": "pull_request", "payload": {"action": "ready_for_review", "sender": {"login": "builder"}, "pull_request": pr(11, A, "row-7")}},
    {"event": "check_run", "payload": {"sender": {"login": "github-actions[bot]"}, "check_run": {
        "id": 501, "name": "engine", "status": "completed", "conclusion": "failure", "head_sha": A, "completed_at": "2026-11-28T09:30:00Z",
        "pull_requests": [{"number": 11}], "html_url": "https://x/run/501"}}},
    {"event": "push", "payload": {"ref": "refs/heads/row-7", "before": A, "after": B, "forced": True, "sender": {"login": "insyncalan"},
                                  "repository": {"pushed_at": 1795000000}}},
    merged(11, B, "row-7", "mergify[bot]", M1),
    merged(12, A, "feature-y", "mergify[bot]", M2, title="Revert x", body="Reverts #11"),
    merged(13, A, "row-9", "human", M3),
    {"event": "push", "payload": {"ref": "refs/tags/v1", "after": T, "sender": {"login": "human"}, "repository": {"pushed_at": 1795000100}}},
    {"event": "release", "payload": {"action": "published", "sender": {"login": "github-actions[bot]"}, "release": {
        "id": 9, "tag_name": "v1", "target_commitish": T, "published_at": "2026-11-28T13:00:00Z"}}},
]
EXPECTED = [  # (event_id, name, ticket, actor, outside_pipeline, result)
    ("github:issue:7:opened", "TICKET_CREATED", "7", "lead", False, "pass"),
    ("github:pr:11:ready:%s:2026-11-28T13:00:00+04:00" % A, "READY_FOR_QA", "7", "builder", False, "not checked"),
    ("github:check_run:501", "CI_RESULT", "7", "github-actions[bot]", False, "fail"),
    ("github:push:refs/heads/row-7:%s" % B, "HEAD_CHANGED", "7", "insyncalan", True, "not checked"),
    ("github:pr:11:merged:%s" % M1, "MERGED", "7", "mergify[bot]", False, "pass"),
    ("github:pr:12:merged:%s" % M2, "PR_REVERTED", "7", "mergify[bot]", False, "pass"),
    ("github:pr:13:merged:%s" % M3, "MERGED", "9", "human", True, "pass"),
    ("github:tag:v1:%s" % T, "TAG_CREATED", None, "human", True, "not checked"),
    ("github:release:v1:9", "RELEASE_PUBLISHED", None, "github-actions[bot]", False, "pass"),
]


def feed(c, items):
    out = []
    for i in items:
        out += c.ingest(i)
    return out


def view(events):
    return [(e["event_id"], e["name"], e["ticket"], e["actor"], e["outside_pipeline"], e["result"]) for e in events]


class CollectorProducers(unittest.TestCase):
    def test_recorded_stream_gives_the_expected_events(self):
        got, sink = [], []
        c = Collector(emit=sink.append, plan_repo=PLAN)
        got = feed(c, STREAM)
        self.assertEqual(view(got), EXPECTED)
        self.assertEqual(sink, got)                                       # handed to emit too
        self.assertEqual(got[1]["head_sha"], A)
        self.assertEqual(got[3]["head_sha"], B)
        self.assertEqual(got[0]["time"], "2026-11-28T12:00:00+04:00")      # Dubai time
        self.assertEqual(c.skipped, [])

    def test_same_stream_twice_gives_no_new_events_and_the_same_ids_on_a_fresh_collector(self):
        c = Collector(plan_repo=PLAN)
        first = feed(c, STREAM)
        self.assertEqual(feed(c, STREAM), [])
        self.assertEqual([e["event_id"] for e in feed(Collector(plan_repo=PLAN), STREAM)], [e["event_id"] for e in first])

    def test_malformed_items_are_listed_and_the_stream_goes_on(self):
        bad = [{"event": "check_run", "delivery": "d1", "payload": {"check_run": {"status": "completed"}}},     # keys missing
               {"event": "pull_request", "delivery": "d2", "payload": {"action": "closed", "pull_request": {"number": "x", "merged": True}}},
               {"event": "push", "delivery": "d3", "payload": {"ref": 5}},                                    # wrong type
               "not an item", None]
        c = Collector(plan_repo=PLAN)
        got = feed(c, bad[:3] + STREAM[:2] + bad[3:] + STREAM[2:])
        self.assertEqual(view(got), EXPECTED)
        self.assertEqual([s[:2] for s in c.skipped], [("check_run", "d1"), ("pull_request", "d2"), ("push", "d3"), (None, None), (None, None)])
        self.assertTrue(all(isinstance(s[2], str) and s[2].endswith("Error") for s in c.skipped))

    def test_a_revert_links_to_its_row_and_a_hand_merge_is_flagged(self):
        c = Collector(plan_repo=PLAN)
        c.ingest(STREAM[1])                                               # PR 11 is row 7
        rev = c.ingest(merged(40, A, "feature-y", "human", M2, title="Revert x", body="Reverts #11"))[0]
        self.assertEqual((rev["name"], rev["ticket"], rev["reverted_pr"], rev["outside_pipeline"]), ("PR_REVERTED", "7", 11, True))
        by_branch = Collector().ingest(merged(41, A, "revert-11-x", "mergify[bot]", M3, title="Revert", body=""))[0]
        self.assertEqual((by_branch["name"], by_branch["reverted_pr"], by_branch["outside_pipeline"]), ("PR_REVERTED", 11, False))
        hand = Collector().ingest(merged(42, A, "row-9", "human", M3))[0]
        self.assertEqual((hand["name"], hand["outside_pipeline"]), ("MERGED", True))


if __name__ == "__main__":
    unittest.main()
