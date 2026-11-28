"""P9b slice 3: Keeper duties 5 and 9 in the collector. Duty 5: a new plan issue is a ticket (TICKET_CREATED, stage 0 row), an edit refreshes the body copy (ISSUE_EDITED).
Duty 9: a published release is RELEASE_PUBLISHED. One test per item; fixtures only. Run: cd engine && python3 -m unittest tests.test_p9b_collector_issues"""
import unittest

from bifrost.collector import Collector, rest_issue_item

PLAN, OTHER = "insyncalan/clark-plan", "insyncalan/clark"


def issue(action="opened", number=1712, repo=PLAN, title="Row 1712 drift", body="what and why", updated="2026-11-27T00:00:00Z", **more):
    p = {"action": action, "sender": {"login": "alan"}, "repository": {"full_name": repo},
         "issue": {"number": number, "title": title, "body": body, "created_at": "2026-11-26T20:00:00Z", "updated_at": updated, "html_url": "https://example.invalid/i/%s" % number,
                   "labels": [{"name": "v1.4"}]}}
    p["issue"].update(more)
    return {"event": "issues", "delivery": "d-%s" % number, "payload": p}


def release(action="published", tag="v1.4.0", rid=900, draft=False, sender="mergify[bot]"):
    return {"event": "release", "delivery": "r-%s" % rid, "payload": {"action": action, "sender": {"login": sender}, "release": {
        "id": rid, "tag_name": tag, "draft": draft, "prerelease": False, "target_commitish": "a" * 40, "published_at": "2026-11-27T08:00:00Z",
        "html_url": "https://example.invalid/r/%s" % rid, "assets": [{"name": "clark-1.4.0-mac.zip"}, {"name": "clark-1.4.0.zip"}]}}}


class Issues(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.c = Collector(self.out.append)

    def test_1_a_new_plan_issue_is_a_ticket_and_only_a_plan_issue(self):
        self.c.ingest(issue())
        self.c.ingest(issue(number=2000, repo=OTHER))                       # the product repo's issues are not plan tickets
        self.c.ingest(issue(number=2001, pull_request={"url": "x"}))        # a PR that GitHub also lists as an issue
        self.assertEqual([(e["name"], e["ticket"], e["title"], e["body"], e["actor"]) for e in self.out], [("TICKET_CREATED", "1712", "Row 1712 drift", "what and why", "alan")])
        self.assertEqual(self.out[0]["event_id"], "github:issue:1712:opened")

    def test_2_seen_live_and_again_in_the_catch_up_is_one_event(self):
        self.c.ingest(issue())
        self.c.catch_up(lambda since: [rest_issue_item(issue()["payload"]["issue"], PLAN)])
        self.assertEqual(len(self.out), 1)

    def test_3_an_edit_refreshes_the_body_copy_once_per_edit(self):
        self.c.ingest(issue("edited", body="new text", updated="2026-11-27T01:00:00Z"))
        self.c.ingest(issue("edited", body="new text", updated="2026-11-27T01:00:00Z"))
        self.c.ingest(issue("edited", body="newer", updated="2026-11-27T02:00:00Z"))
        self.assertEqual([(e["name"], e["body"]) for e in self.out], [("ISSUE_EDITED", "new text"), ("ISSUE_EDITED", "newer")])

    def test_4_a_published_release_is_release_published_with_its_tag_and_assets(self):
        self.c.ingest(release())
        self.c.ingest(release("created", rid=901, tag="v1.4.1", draft=True))   # a draft is not published
        self.c.ingest(release(rid=902, tag="v1.4.2", sender="alan"))
        got = [(e["name"], e["evidence"], e["head_sha"], e["assets"], e["outside_pipeline"]) for e in self.out]
        self.assertEqual(got, [("RELEASE_PUBLISHED", "v1.4.0", "a" * 40, ["clark-1.4.0-mac.zip", "clark-1.4.0.zip"], False),
                               ("RELEASE_PUBLISHED", "v1.4.2", "a" * 40, ["clark-1.4.0-mac.zip", "clark-1.4.0.zip"], True)])      # a hand release is flagged

    def test_a_draft_release_with_action_published_is_not_published(self):
        self.c.ingest(release(action="published", rid=903, tag="v1.4.3", draft=True))
        self.assertEqual(self.out, [])


if __name__ == "__main__":
    unittest.main()
