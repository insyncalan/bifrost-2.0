"""Row 2259: the events feed (1) does not call a poll of only comment-like items an unreadable source (IGNORED_TYPES), (2) takes a ticket in when GitHub sends 'labeled' with the label Bifrost 2.0 and no (or a very late) 'opened', with the SAME event id as 'opened'.
Fakes only (the recording guard, stub KVLedger, fake events.list and Dum-E send of test_defect_2209); tmp dirs; nothing live, no network. No test is skipped."""
import json
import unittest

import test_g11_feed_intake as base
from test_g11_feed_intake import opened, PLAN
from test_defect_2209 import Live, LINE
from bifrost import collector, poller

CODE = "insyncalan/bifrost-2.0"


def labeled(i, n, label="Bifrost 2.0", repo=PLAN, pr=False, action="labeled"):
    ev = opened(i, n, repo=repo, pr=pr)
    ev["payload"]["action"] = action
    ev["payload"]["label"] = {"name": label} if not isinstance(label, dict) and label is not None else label
    if label is None:
        del ev["payload"]["label"]
    return ev


def comment(i):
    return {"id": str(i), "type": "IssueCommentEvent", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "created", "issue": {"number": 7}}}


def ingest_all(col, *events):
    out = []
    for ev in events:
        item = poller.map_event(ev)
        out += col.ingest(item)
    return out


class Ignored(Live):
    def last_id(self):
        with open(self.state) as f:
            return json.load(f)["last_id"]

    def test_a_poll_of_only_ignored_types_is_a_quiet_ok(self):      # AP1
        self.set_flag()
        rc, out, err = self.run_live([comment(i) for i in range(9, 4, -1)])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(self.feed_lines(out)), 1, out)
        self.assertEqual(LINE.search(out).groups(), ("0", "0", "0"))
        self.assertIn("ignored=5", out)
        self.assertNotIn("NOT CHECKED", out + err)
        self.assertEqual((self.store, self.kvl.guard.calls), ({}, []))      # nothing written
        self.assertEqual(self.last_id(), 9)      # the cursor moved on, so the same comments are not read again
        unknown = {"id": "20", "type": "MemberEvent", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "added"}}
        rc, out, err = self.run_live([unknown])
        self.assertEqual(rc, 2, out)
        self.assertEqual(len(self.feed_lines(out)), 1, out)
        self.assertIn("NOT CHECKED: events=0 from a source with 1 new items", out)
        rc, out, err = self.run_live([comment(31), opened(30, 12)])      # a mapped item in the same poll gives its event as today
        self.assertEqual((rc, sorted(self.store)), (0, ["12"]), out + err)
        self.assertEqual(LINE.search(out).groups(), ("1", "1", "0"))

    def test_the_ignored_list_is_named_and_short(self):
        self.assertEqual(sorted(poller.IGNORED_TYPES), sorted(["IssueCommentEvent", "PullRequestReviewEvent", "PullRequestReviewCommentEvent", "WatchEvent", "ForkEvent", "CreateEvent", "DeleteEvent"]))
        for t in poller.IGNORED_TYPES:
            self.assertIsNone(poller.map_event({"id": "1", "type": t, "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {}}), t)


class LabeledIntake(unittest.TestCase):
    def col(self):
        return collector.Collector(plan_repo=PLAN)

    def test_a_labeled_bifrost_issue_without_an_opened_event_reaches_the_intake(self):      # AP2
        c = self.col()
        got = ingest_all(c, labeled(1, 40))
        self.assertEqual([(e["name"], e["ticket"], e["event_id"]) for e in got], [("TICKET_CREATED", "40", "github:issue:40:opened")])
        for case, ev in {"labeled other label": labeled(2, 41, "bug"), "unlabeled": labeled(3, 42, action="unlabeled"), "assigned": labeled(4, 43, action="assigned"),
                         "labeled on a PR": labeled(5, 44, pr=True), "labeled in another repo": labeled(6, 45, repo=CODE)}.items():
            c2 = self.col()
            self.assertEqual(ingest_all(c2, ev), [], case)
            self.assertEqual(c2.skipped, [], case)
        c3 = self.col()
        both = ingest_all(c3, labeled(7, 46), opened(8, 46))      # labeled, then a late real opened: one event
        self.assertEqual([e["event_id"] for e in both], ["github:issue:46:opened"])
        self.assertEqual([e["name"] for e in ingest_all(self.col(), opened(9, 47))], ["TICKET_CREATED"])      # opened only, as today

    def test_the_pull_request_labeled_case_is_still_dropped_2259(self):      # AP4
        c = self.col()
        ev = {"id": "1", "type": "PullRequestEvent", "actor": {"login": "x"}, "repo": {"name": CODE},
              "payload": {"action": "labeled", "label": {"name": "Bifrost 2.0"}, "pull_request": {"number": 5, "head": {"sha": "a" * 40, "ref": "r"}, "title": "t", "body": "", "updated_at": "2026-12-01T04:00:00Z", "user": {"login": "x"}}}}
        self.assertEqual(ingest_all(c, ev), [])
        self.assertEqual(c.dropped, [("pull_request", "labeled")])

    def test_hostile_labeled_events_are_not_checked_item_by_item(self):      # AP5
        bad = {"label missing": labeled(1, 50, None), "label a number": labeled(2, 51, 7), "label a list": labeled(3, 52, ["Bifrost 2.0"]), "label a 100000-char name": labeled(4, 53, "x" * 100000)}
        c = self.col()
        for name, ev in bad.items():
            self.assertEqual(ingest_all(c, ev), [], name)
        none_issue = labeled(5, 54)
        none_issue["payload"]["issue"] = None
        self.assertEqual(ingest_all(c, none_issue), [], "issue None")
        text_action = labeled(6, 55)
        text_action["payload"]["action"] = 5
        self.assertEqual(ingest_all(c, text_action), [], "action not text")
        self.assertEqual(len(c.skipped), 6, c.skipped)      # every one named as not read, none raised
        good = ingest_all(c, labeled(7, 56))      # the good item after them is still taken in
        self.assertEqual([e["ticket"] for e in good], ["56"])


class LabeledThroughTheFeed(Live):
    def test_a_repeated_labeled_event_creates_the_row_once(self):      # AP3
        self.set_flag()
        rc, out, err = self.run_live([labeled(5, 60), labeled(4, 60)])      # the same ticket labeled twice in one poll
        self.assertEqual((rc, sorted(self.store)), (0, ["60"]), out + err)
        self.assertEqual([(c["mode"], c["key"]) for c in self.kvl.guard.calls], [("create", "60")])
        before = dict(self.store["60"])
        rc, out, err = self.run_live([opened(7, 60), labeled(6, 60)], last_id=1)      # a late opened and a repeat labeled in a later poll
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(self.kvl.guard.calls), 1)      # no second create, no overwrite
        self.assertEqual(self.store["60"], before)
        self.assertIn("ticket 60 exists", out)

    def test_a_failed_creation_is_not_checked_and_the_next_poll_tries_again(self):      # AP3
        self.set_flag()
        rc, out, err = self.run_live([labeled(5, 61)], send=lambda op, *a, **k: {"status": "error"})
        self.assertEqual((rc, self.store), (2, {}), out + err)
        self.assertIn("NOT CHECKED: ticket 61", out)
        with open(self.state) as f:
            self.assertEqual(json.load(f)["last_id"], 1)      # the cursor did not move
        rc, out, err = self.run_live([labeled(5, 61)], keep_state=True)
        self.assertEqual((rc, sorted(self.store)), (0, ["61"]), out + err)


if __name__ == "__main__":
    unittest.main()
