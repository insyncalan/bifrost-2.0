"""Row 2398 (Bifrost Defect): the READY_FOR_QA of a PR titled "Row N" must set ticket N. Row 2042 made attribution branch (exactly row-<digits>) or plan link only, never the title;
this row changes that for ONE case: a PR by the allowed author whose branch and body give nothing, and whose title holds exactly one distinct "Row N" (N digits). Everything else is unchanged:
the branch and the plan link win, the author check stays, the first mapping of a PR is kept, a title with no Row N or with two different rows is ticket null and a NOT CHECKED line.
Pure collector calls; no network, no KV."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_sa_collector_row_attribution import ALLOWED, H1, H2, PLAN, prp, ready, one  # noqa: E402
from bifrost import pr_set  # noqa: E402
from bifrost.collector import Collector  # noqa: E402


def opened(n, head, branch, **kw):
    return {"event": "pull_request", "payload": {"action": "opened", "sender": {"login": "builder"}, "pull_request": dict(prp(n, head, branch, **kw), draft=False)}}


class TitleRow(unittest.TestCase):
    def test_title_row_n_sets_ticket_on_ready_for_qa(self):      # AP1
        ev = one(ready(1407, H1, "team-stark-2390-x", title="Row 2390: the ready tick sets the owner from the card Team"))
        self.assertEqual([(e["name"], e["ticket"]) for e in ev], [("READY_FOR_QA", "2390")])

    def test_row_gets_head_sha_and_pr_from_the_event(self):      # AP2: the event carries ticket, the 40 hex head and the PR; the existing pr_set route sets the row pr from it
        ev = one(ready(1409, H2, "team-stark-2394-x", title="Row 2394: the feed intake cron line"))[0]
        self.assertEqual((ev["ticket"], ev["head_sha"], ev["pr"]), ("2394", H2, 1409))
        got = pr_set.plan({"row": 2394, "stage": 2}, ev, "pr-set")
        self.assertEqual((got["result"], got["new"]["pr"]), ("set", 1409), got)

    def test_no_row_or_two_rows_in_title_is_not_checked(self):      # AP3
        for title in ("a fix with no row", "Row 12 and Row 13 together", "Row twelve"):
            with self.subTest(title=title):
                c = Collector(plan_repo=PLAN)
                ev = c.ingest(ready(11, H1, "feature-x", title=title))
                self.assertEqual([e["ticket"] for e in ev], [None])
                self.assertEqual(len([x for x in c.not_checked if "no usable Row N in the title of PR 11 " in x]), 1, c.not_checked)
        c = Collector(plan_repo=PLAN)      # the same row twice is one row
        self.assertEqual([e["ticket"] for e in c.ingest(ready(11, H1, "feature-x", title="Row 12: part of Row 12"))], ["12"])

    def test_replay_of_1407_and_1409_events_and_branch_still_wins(self):      # AP4
        for n, head, title, want in ((1407, H1, "Row 2390: the ready tick sets the owner", "2390"), (1409, H2, "Row 2394: the feed intake cron line", "2394")):
            self.assertEqual(one(ready(n, head, "team-x", title=title))[0]["ticket"], want, n)
        self.assertEqual(one(ready(21, H1, "row-2042", title="Row 77: other"))[0]["ticket"], "2042", "the branch wins over the title")
        link = "see https://github.com/%s/issues/55" % PLAN
        self.assertEqual(one(ready(22, H1, "feature-x", title="Row 77: other", body=link))[0]["ticket"], "55", "the plan link wins over the title")

    def test_other_author_title_not_attributed(self):
        self.assertEqual(one(ready(31, H1, "feature-x", title="Row 2042: x", author="someone-else"))[0]["ticket"], None)

    def test_first_mapping_is_kept_and_a_second_pr_does_not_take_a_mapped_ticket(self):
        c = Collector(plan_repo=PLAN)
        self.assertEqual(c.ingest(opened(41, H1, "feature-a", title="Row 50: first"))[0]["ticket"], "50")
        self.assertEqual(c.ingest(ready(41, H2, "feature-a", title="Row 99: edited later"))[0]["ticket"], "50", "an edited title never moves a mapped PR")
        self.assertEqual(c.ingest(ready(42, "%040x" % 9, "feature-b", title="Row 50: second"))[0]["ticket"], None)
        self.assertTrue(any("claims a ticket already mapped to PR 41" in x for x in c.not_checked), c.not_checked)

    def test_a_revert_title_attributes_nothing(self):
        self.assertEqual(one(ready(51, H1, "revert-1", title="Revert \"Row 60: x\""))[0]["ticket"], None)

    def test_a_row_number_inside_a_word_is_not_a_row(self):
        for title in ("Arrow 12 fix", "Row 0: zero", "Row 12345678: too long", "Row 1٣: arabic digit"):
            with self.subTest(title=title):
                self.assertEqual(one(ready(61, H1, "feature-x", title=title))[0]["ticket"], None)


if __name__ == "__main__":
    unittest.main()
