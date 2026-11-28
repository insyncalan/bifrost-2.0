"""A1: the hourly run reads the state of the issues that are not on the board (ONE GraphQL read of repository issues of the plan repo, only those tickets), and hands it to
drift.board_vs_ledger: closed explains not_on_board, open and unread do not. Fixtures only: no network, no token.
Run: cd engine && python3 -m unittest tests.test_p9b_issue_states"""
import json
import os
import re
import tempfile
import unittest

from bifrost import drift_job, dume, hourly

T0 = 1_795_000_000


def env(ticket, seq, kind, stage):
    return {"ticket": ticket, "seq": seq, "source": "engine", "source_id": f"{ticket}-{seq}", "event": {"kind": kind}, "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": T0}


class IssueHttp:
    """answers the issue query: states = {number: (state, stateReason)}; a number not in it is null (no such issue); fail -> status 500; calls recorded."""
    def __init__(self, states=None, fail=False, errors=False):
        self.states, self.fail, self.errors, self.calls = states or {}, fail, errors, []

    def __call__(self, method, url, headers, data=None):
        self.calls.append((method, url, headers.get("Authorization"), data))
        if self.fail:
            return 500, None, None
        nums = [int(n) for n in re.findall(r"issue\(number:\s*(\d+)\)", data["query"])]
        repo = {f"i{n}": ({"state": self.states[n][0], "stateReason": self.states[n][1]} if n in self.states else None) for n in nums}
        body = {"data": {"repository": repo}}
        if self.errors:
            body["errors"] = [{"type": "NOT_FOUND"}]
        return 200, None, body


class Reads(unittest.TestCase):
    def make(self, http):
        return hourly.Transport(http, "tok-fixture", ["o/r"], "o", 3, {})

    def test_1_closed_completed_closed_not_planned_and_open_are_the_three_strings(self):
        h = IssueHttp({1: ("CLOSED", "COMPLETED"), 2: ("CLOSED", "NOT_PLANNED"), 3: ("OPEN", None)})
        self.assertEqual(self.make(h).issue_states(["1", "2", "3"]), {"1": "closed completed", "2": "closed not_planned", "3": "open"})

    def test_2_one_read_only_the_tickets_asked_in_the_plan_repo(self):
        h = IssueHttp({5: ("OPEN", None), 6: ("OPEN", None)})
        self.make(h).issue_states(["5", "6"])
        self.assertEqual(len(h.calls), 1)
        m, url, auth, data = h.calls[0]
        self.assertEqual((m, url.endswith("/graphql"), auth), ("POST", True, "Bearer tok-fixture"))
        self.assertEqual(sorted(re.findall(r"issue\(number:\s*(\d+)\)", data["query"])), ["5", "6"])
        self.assertEqual(data["variables"], {"owner": "o", "name": "clark-plan"})
        self.assertNotIn("mutation", data["query"])

    def test_3_closed_with_another_or_no_reason_has_an_entry_missing_issue_has_none(self):
        h = IssueHttp({1: ("CLOSED", "DUPLICATE"), 2: ("OPEN", None), 4: ("CLOSED", None)}, errors=True)
        self.assertEqual(self.make(h).issue_states(["1", "2", "3", "4", "x"]), {"1": "closed duplicate", "2": "open", "4": "closed no reason"})

    def test_a_non_numeric_ticket_is_not_in_the_query_and_the_digit_ones_are_read(self):
        h = IssueHttp({12: ("OPEN", None)})
        self.assertEqual(self.make(h).issue_states(["12", "abc"]), {"12": "open"})
        q = h.calls[0][3]["query"]
        self.assertIn("i12:issue(number:12)", q)
        self.assertNotIn("abc", q)

    def test_4_a_read_error_is_none_and_no_tickets_is_no_call(self):
        self.assertIsNone(self.make(IssueHttp(fail=True)).issue_states(["1"]))
        h = IssueHttp()
        self.assertEqual(self.make(h).issue_states([]), {})
        self.assertEqual(h.calls, [])

        def boom(*a, **k):
            raise OSError("down")
        self.assertIsNone(self.make(boom).issue_states(["1"]))


class FakeTransport:
    def __init__(self, board, states):
        self.b, self.s, self.asked = board, states, []

    def board(self):
        return self.b

    def github_facts(self, since):
        return []

    def issue_states(self, tickets):
        self.asked.append(list(tickets))
        return self.s


class Job(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="a1-")
        self.addCleanup(self.dir.cleanup)
        self.gw = dume.Gateway(os.path.join(self.dir.name, "l.db"), now=lambda: T0, alert=lambda a: None)
        self.addCleanup(self.gw.close)
        for t in ("11", "12", "13", "14", "15"):      # ledger rows 11..15 at stage 2 (Build) with a release unset
            self.gw.append(env(t, 1, "TICKET_CREATED", 0))
            self.gw.append(env(t, 2, "BRANCH_CREATED", 2))
        self.log = os.path.join(self.dir.name, "log.jsonl")
        self.board = {"11": {"status": "2 Build", "release": None}, "12": {"status": "2 Build", "release": None}}      # 13, 14, 15 are not on the board

    def run_hour(self, t, hour=0):
        return drift_job.run_hour(t, self.gw, self.log, T0 + hour * 3600, lambda o: None)

    def lines(self):
        return [json.loads(x) for x in open(self.log, encoding="utf-8")]

    def test_5_closed_explains_open_and_unread_do_not(self):
        t = FakeTransport(self.board, {"13": "closed completed", "14": "closed not_planned", "15": "open"})
        self.run_hour(t)
        by = {l["ticket"]: (l["explained"], l["reason"]) for l in self.lines() if l.get("kind") == "not_on_board"}
        self.assertEqual([by[k][0] for k in ("13", "14", "15")], [True, True, False])
        self.assertIn("closed", by["13"][1])
        self.assertIn("issue open", by["15"][1])

    def test_6_only_the_tickets_not_on_the_board_are_asked_once(self):
        t = FakeTransport(self.board, {})
        self.run_hour(t)
        self.assertEqual(t.asked, [["13", "14", "15"]])

    def test_7_a_read_error_is_one_not_checked_line_and_the_cards_stay_unexplained(self):
        t = FakeTransport(self.board, None)
        got = self.run_hour(t)
        nc = [l for l in self.lines() if "line" in l]
        self.assertEqual(len(nc), 1)
        self.assertTrue(nc[0]["line"].startswith("NOT CHECKED") and "issue" in nc[0]["line"])
        self.assertEqual([l["explained"] for l in self.lines() if l.get("kind") == "not_on_board"], [False, False, False])
        self.assertTrue(got["checked"])

    def test_8_a_ticket_with_no_entry_is_counted_not_checked(self):
        self.run_hour(FakeTransport(self.board, {"13": "closed completed"}))
        nc = [l["line"] for l in self.lines() if "line" in l]
        self.assertEqual(len(nc), 1)
        self.assertIn("2", nc[0])

    def test_9_no_board_means_no_issue_read_and_a_full_board_means_none_either(self):
        t = FakeTransport(None, {})
        self.run_hour(t)
        self.assertEqual(t.asked, [])
        t = FakeTransport({k: {"status": "2 Build", "release": None} for k in ("11", "12", "13", "14", "15")}, {})
        self.run_hour(t)
        self.assertEqual(t.asked, [])

    def test_10_same_input_twice_same_lines(self):
        s = {"13": "closed completed", "14": "open"}
        self.run_hour(FakeTransport(self.board, s))
        first = self.lines()
        self.run_hour(FakeTransport(self.board, s))
        self.assertEqual(self.lines(), first)
