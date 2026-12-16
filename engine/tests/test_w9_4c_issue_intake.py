"""W9-4c: plan-issue intake. The Collector turns an edit of the five-item section into BODY_CHANGED (evidence = the section hash), a close into the fact ISSUE_CLOSED, and drops labels, assignments, review
decisions and mergeable_state (listed in `dropped`). The feed names the edit by the ticket's stage, compares it with the ledger's last hash, and refreshes the ISSUEBODY copy once per new hash."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, feed, ledger  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
from bifrost.ready import five_items_hash  # noqa: E402

PLAN = "org/plan"


def body(cases="1. it works | test: tests/a.py::test_a", extra=""):
    return "intro %s\n\n## Five items\nSize: S\n%s\n\n## Notes\nfree text\n" % (extra, cases)


def issue_event(i, action, text, at="2026-11-28T09:00:00Z", **more):
    return {"id": str(i), "type": "IssuesEvent", "created_at": at, "actor": {"login": "lead"}, "repo": {"name": PLAN},
            "payload": {"action": action, "label": {"name": "bug"}, "issue": dict({"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z", "updated_at": at, "body": text}, **more)}}


class Fake:
    def __init__(self, events):
        self.events = events

    def __call__(self, repo, etag, page):
        return {"status": 200, "etag": "e%d" % len(self.events), "poll_interval": 60, "items": self.events if page == 1 else [], "next_page": None}


class Collect(unittest.TestCase):
    def feed(self, *evs):
        from bifrost import poller
        col, out = Collector(plan_repo=PLAN), []
        col.emit = out.append
        poller.poll_once(Fake(list(reversed(evs))), PLAN, {"last_id": 0}, col.ingest, prime=False)
        return col, out

    def test_an_edit_of_the_section_is_a_body_changed_with_the_hash_and_every_edit_is_its_own_event(self):
        a, b = body(), body("1. it works | test: tests/a.py::test_a\n2. more | test: tests/a.py::test_b")
        col, out = self.feed(issue_event(1, "opened", a), issue_event(2, "edited", b, "2026-11-28T09:10:00Z"), issue_event(3, "edited", a, "2026-11-28T09:20:00Z"))
        self.assertEqual([e["name"] for e in out], ["TICKET_CREATED", "BODY_CHANGED", "BODY_CHANGED"])
        self.assertEqual([e["body_hash"] for e in out], [five_items_hash(a), five_items_hash(b), five_items_hash(a)])      # a flip back is a new event
        self.assertEqual((out[1]["evidence"], out[1]["ticket"], out[1]["actor"]), (five_items_hash(b), "7", "lead"))
        self.assertEqual(len({e["event_id"] for e in out}), 3)
        col2, again = self.feed(issue_event(2, "edited", b, "2026-11-28T09:10:00Z"), issue_event(2, "edited", b, "2026-11-28T09:10:00Z"))
        self.assertEqual(len(again), 1)      # the same edit twice is one event

    def test_close_is_a_fact_and_labels_assignments_and_edits_without_a_section_are_dropped_and_listed(self):
        col, out = self.feed(issue_event(1, "closed", body(), closed_at="2026-11-28T10:00:00Z"), issue_event(2, "labeled", body()), issue_event(3, "assigned", body()), issue_event(4, "edited", "no section here"))
        self.assertEqual([e["name"] for e in out], ["ISSUE_CLOSED"])
        self.assertEqual(sorted(col.dropped), [("issues", "assigned"), ("issues", "edited without a five-item section"), ("issues", "labeled")])

    def test_a_pull_request_label_or_review_action_is_dropped_not_an_event(self):
        pr = {"number": 11, "title": "row 7", "head": {"sha": "%040x" % 7, "ref": "row-7-x"}, "updated_at": "2026-11-28T09:00:00Z", "mergeable_state": "dirty"}
        col = Collector(plan_repo=PLAN)
        for act in ("labeled", "review_requested", "synchronize"):
            self.assertEqual(col.ingest({"event": "pull_request", "delivery": "1", "payload": {"action": act, "pull_request": pr, "sender": {"login": "x"}, "repository": {"full_name": PLAN}}}), [])
        self.assertEqual(len(col.dropped), 3)


class Key(unittest.TestCase):
    def test_the_refresh_key_has_no_slash_and_a_new_hash_is_a_new_key(self):
        import types
        import unittest.mock
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import feed_events
        from bifrost import poller
        sent = []
        fake = types.SimpleNamespace(send=lambda op, repo, target, payload, requester, key, reason="", wait=90: sent.append((op, key, reason, wait)) or {"status": "queued"})
        with unittest.mock.patch.dict(sys.modules, {"dume_client": fake}):
            r = feed_events.dume_refresh("insyncalan/clark-plan", "poller")
            self.assertTrue(r("7", "a" * 64) and r("7", "b" * 64))
        self.assertEqual([x[0] for x in sent], ["issue.get", "issue.get"])
        self.assertEqual(sent[0][2], "refresh ISSUEBODY")
        for _, k, _, _ in sent:
            self.assertRegex(k, poller.KEY_OK)
        self.assertNotEqual(sent[0][1], sent[1][1])


if __name__ == "__main__":
    unittest.main()
