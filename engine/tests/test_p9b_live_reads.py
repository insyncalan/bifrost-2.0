"""P9b S4-S6: the live reads as adapters behind an injected transport (fixtures here; no network, no credential).
S4 the real mergeable_state read (one pulls/N per queued PR), S5 the GitHub Events read -> facts, S6 the board read (GraphQL, REST failover).
One test per box. Run: cd engine && python3 -m unittest tests.test_p9b_live_reads"""
import calendar
import time
import unittest

from bifrost import live_reads
from bifrost.collector import EtagPoller

H = "c" * 40
HOUR = 3600


class Net:
    """transport(path, headers) -> (status, etag, body); answers[path] is a list consumed in order; an Exception in it is raised."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, path, headers):
        self.calls.append((path, dict(headers)))
        a = self.answers[path].pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def pull(state, n=2500, labels=("queue",)):
    return {"number": n, "title": "Row 1712 fix", "state": "open", "merged": False, "mergeable_state": state, "updated_at": "2026-11-27T02:00:00Z",
            "head": {"sha": H, "ref": "team-cap-1712-27-11"}, "labels": [{"name": x} for x in labels], "html_url": "https://example.invalid/pr/%s" % n, "user": {"login": "cap"}}


QUEUED = [pull("unknown")]


class S4Mergeable(unittest.TestCase):
    def test_1_unknown_gives_no_fact_then_dirty_gives_one(self):
        net = Net({"/repos/o/r/pulls/2500": [(200, "e1", pull("unknown")), (200, "e2", pull("dirty"))]})
        st, p = {}, EtagPoller(net)
        a = live_reads.mergeable_items(p, "o/r", QUEUED, 10, st)
        b = live_reads.mergeable_items(p, "o/r", QUEUED, 11, st)
        self.assertEqual((a["items"], a["lines"]), ([], []))
        self.assertEqual([i["payload"]["pull_request"]["mergeable_state"] for i in b["items"]], ["dirty"])
        self.assertEqual(net.calls[1][1], {"If-None-Match": "e1"})          # the second read carries the ETag of the first

    def test_2_unknown_for_three_hours_is_a_not_checked_line_never_clean(self):
        net = Net({"/repos/o/r/pulls/2500": [(200, "e", pull("unknown")), (304, None, None), (304, None, None), (304, None, None)]})
        st, p, out = {}, EtagPoller(net), []
        for hour in (10, 11, 12, 13):
            out.append(live_reads.mergeable_items(p, "o/r", QUEUED, hour, st))
        self.assertEqual([len(o["lines"]) for o in out], [0, 0, 0, 1])
        self.assertTrue(out[3]["lines"][0]["line"].startswith("NOT CHECKED: mergeable_state of PR 2500 still unknown"))
        self.assertEqual(out[3]["lines"][0]["key"], "not-checked:mergeable:2500:%s" % H)
        self.assertTrue(all(o["items"] == [] for o in out))

    def test_3_a_read_error_and_a_not_queued_pr_are_handled(self):
        net = Net({"/repos/o/r/pulls/2500": [OSError("down")]})
        got = live_reads.mergeable_items(EtagPoller(net), "o/r", [pull("dirty", labels=("v1.4",)), pull("dirty")], 10, {})
        self.assertEqual(got["items"], [])
        self.assertEqual(len(net.calls), 1)                                 # the unlabelled PR is not read at all
        self.assertTrue(got["lines"][0]["line"].startswith("NOT CHECKED: PR 2500 could not be read"))


def event(kind, payload, at, eid, repo="o/r"):
    return {"id": eid, "type": kind, "created_at": at, "repo": {"name": repo}, "actor": {"login": "alan"}, "payload": payload}


def merged_pr(n, row, at):
    return event("PullRequestEvent", {"action": "closed", "number": n, "pull_request": {"number": n, "title": "Row %s fix" % row, "merged": True,
                 "merge_commit_sha": "d" * 40, "merged_at": at, "head": {"sha": H, "ref": "team-cap-%s" % row}, "merged_by": {"login": "mergify[bot]"}}}, at, "ev%s" % n)


class S5Events(unittest.TestCase):
    def test_1_304_means_nothing_new_and_a_server_error_is_none_not_empty(self):
        self.assertEqual(live_reads.github_facts(EtagPoller(Net({"/repos/o/r/events?per_page=100&page=1": [(304, None, None)]})), ["o/r"], 0), [])
        self.assertIsNone(live_reads.github_facts(EtagPoller(Net({"/repos/o/r/events?per_page=100&page=1": [(500, None, None)]})), ["o/r"], 0))

    def test_2_two_repos_become_facts_in_time_order_and_older_than_since_is_dropped(self):
        a = [merged_pr(1, "1701", "2026-11-27T05:00:00Z"), merged_pr(2, "1702", "2026-11-27T01:00:00Z")]          # newest first, as GitHub lists them
        b = [merged_pr(3, "1703", "2026-11-27T04:00:00Z")]
        net = Net({"/repos/o/r/events?per_page=100&page=1": [(200, "x", a)], "/repos/o/p/events?per_page=100&page=1": [(200, "y", b)]})
        since = calendar.timegm(time.strptime("2026-11-27T03:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))
        got = live_reads.github_facts(EtagPoller(net), ["o/r", "o/p"], since)
        self.assertEqual([(f["name"], f["ticket"]) for f in got], [("MERGED", "1703"), ("MERGED", "1701")])
        self.assertTrue(all(f["source"] == "github" for f in got))


    def test_3_a_third_page_still_inside_the_window_is_not_checked_never_a_silent_cut(self):
        def page(i):
            return [merged_pr(i * 1000 + k, "17%02d" % (k % 99), "2026-11-27T05:00:00Z") for k in range(100)]
        net = Net({"/repos/o/r/events?per_page=100&page=%d" % i: [(200, "x%d" % i, page(i))] for i in (1, 2, 3)})
        since = calendar.timegm(time.strptime("2026-11-27T03:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))
        self.assertIsNone(live_reads.github_facts(EtagPoller(net), ["o/r"], since))

    def test_4_an_event_exactly_at_since_is_taken_and_one_second_older_is_not(self):
        since = calendar.timegm(time.strptime("2026-11-27T03:00:00Z", "%Y-%m-%dT%H:%M:%SZ"))     # the hourly window start

        def facts(at):
            net = Net({"/repos/o/r/events?per_page=100&page=1": [(200, "x", [merged_pr(7, "1707", at)])]})
            return live_reads.github_facts(EtagPoller(net), ["o/r"], since)
        self.assertEqual([f["ticket"] for f in facts("2026-11-27T03:00:00Z")], ["1707"])           # on the start: kept
        self.assertEqual(facts("2026-11-27T02:59:59Z"), [])                                         # one second before: dropped
        self.assertEqual([f["ticket"] for f in facts("2026-11-27T03:00:01Z")], ["1707"])           # one second after: kept


class S6Board(unittest.TestCase):
    """The ticket of a card is its content issue number: clark-plan #N = ledger row N (Wanda 27-11 09:55). The 'Row N' in a title is not read."""
    NODES = [{"number": 1712, "title": "Row 5 fix", "status": "3 Build", "release": "1.4"}, {"number": 2001, "title": "no row id here", "status": "0 Backlog", "release": None}]

    def test_1_graphql_failing_falls_back_to_rest_and_both_failing_is_none(self):
        def bad():
            raise OSError("graphql down")
        got = live_reads.board_read(bad, lambda: self.NODES)
        self.assertEqual(got, {"1712": {"status": "3 Build", "release": "1.4"}, "2001": {"status": "0 Backlog", "release": None}})
        self.assertIsNone(live_reads.board_read(bad, bad))
        self.assertEqual(live_reads.board_read(lambda: self.NODES, bad), got)             # GraphQL ok: REST is not called

    def test_2_the_issue_number_is_the_ticket_and_a_row_n_in_the_title_is_ignored(self):
        got = live_reads.board_read(lambda: [{"number": 1712, "title": "Row 5 fix", "status": "3 Build", "release": None}], lambda: [])
        self.assertEqual(list(got), ["1712"])                                              # not "5"

    def test_3_a_card_without_an_issue_number_is_ignored_and_the_first_card_of_a_number_wins(self):
        nodes = [{"number": None, "title": "Draft email", "status": "0 Backlog", "release": None}, {"title": "no number key", "status": None, "release": None},
                 {"number": True, "title": "x", "status": None, "release": None}, {"number": "1712", "title": "text number", "status": None, "release": None},
                 {"number": 7, "title": "a", "status": "1 Ready", "release": None}, {"number": 7, "title": "b", "status": "2 Build", "release": None}]
        self.assertEqual(live_reads.board_read(lambda: nodes, lambda: []), {"7": {"status": "1 Ready", "release": None}})


if __name__ == "__main__":
    unittest.main()
