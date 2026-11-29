"""P1 (C4, AP1-AP5): pickup fills each lead to 10 in Build; a shortfall is a digest line. Shadow only: the plan is returned, nothing is sent. Fakes only."""
import unittest

from bifrost.pickup import digest_lines, pickup_plan


def ok(ticket, lead):
    return {"result": "pass", "failing": []}


def only(bad):
    def check(ticket, lead):
        if ticket in bad:
            return {"result": "fail", "failing": [{"check": bad[ticket], "why": "x"}]}
        return {"result": "pass", "failing": []}
    return check


class Fill(unittest.TestCase):
    def test_a_lead_below_10_gets_the_queue_top(self):
        got = pickup_plan({"Stark": 9}, ["Stark"], ["T1", "T2"], 10, ok)
        self.assertEqual(got["entries"], [("Stark", "T1")])
        self.assertEqual(got["shortfall"], [])
        got = pickup_plan({"Stark": 8}, ["Stark"], ["T1", "T2", "T3"], 10, ok)
        self.assertEqual(got["entries"], [("Stark", "T1"), ("Stark", "T2")])

    def test_a_lead_at_10_gets_nothing(self):
        for have in (10, 12):
            got = pickup_plan({"Stark": have}, ["Stark"], ["T1"], 10, ok)
            self.assertEqual(got, {"entries": [], "shortfall": [], "skipped": []})

    def test_a_ticket_is_entered_once_per_sweep(self):
        got = pickup_plan({"Stark": 9, "Banner": 9}, ["Stark", "Banner"], ["T1"], 10, ok)
        self.assertEqual(got["entries"], [("Stark", "T1")])
        self.assertEqual(got["shortfall"], [("Banner", 9, 1, "no enterable ticket in the queue")])
        got = pickup_plan({"Stark": 0}, ["Stark"], ["T1", "T1"], 2, ok)
        self.assertEqual(got["entries"], [("Stark", "T1")])


class Digest(unittest.TestCase):
    def test_a_shortfall_is_in_the_digest(self):
        got = pickup_plan({"Stark": 7, "Banner": 10}, ["Stark", "Banner"], [], 10, ok)
        self.assertEqual(got["shortfall"], [("Stark", 7, 3, "the queue is empty")])
        self.assertEqual(digest_lines(got), ["Stark: 7 of 10 in Build, short by 3 (the queue is empty)"])

    def test_no_shortfall_no_line(self):
        self.assertEqual(digest_lines({"entries": [], "shortfall": [], "skipped": []}), [])

    def test_a_partial_fill_is_short_by_the_rest(self):
        got = pickup_plan({"Stark": 8}, ["Stark"], ["T1"], 10, ok)
        self.assertEqual(got["shortfall"], [("Stark", 8, 1, "no enterable ticket in the queue")])


class Partial(unittest.TestCase):
    def test_a_lead_that_gets_one_entry_and_stays_short_reads_of_ten(self):
        got = pickup_plan({"Stark": 7}, ["Stark"], ["1", "2", "3"], 10, only({"2": "claim", "3": "claim"}))
        self.assertEqual(got["entries"], [("Stark", "1")])
        self.assertEqual(digest_lines(got), ["Stark: 8 of 10 in Build, short by 2 (no enterable ticket in the queue)"])

    def test_the_line_reads_of_the_limit_whatever_the_fill(self):
        for entered in range(0, 4):
            queue = [str(i) for i in range(entered)] + ["x"]
            got = pickup_plan({"Stark": 5}, ["Stark"], queue, 10, only({"x": "claim"}))
            self.assertEqual(len(got["entries"]), entered)
            self.assertEqual(digest_lines(got), ["Stark: %d of 10 in Build, short by %d (no enterable ticket in the queue)" % (5 + entered, 5 - entered)] if entered < 5 else [])


class Skip(unittest.TestCase):
    def test_a_failing_ticket_is_skipped(self):
        got = pickup_plan({"Stark": 9}, ["Stark"], ["T1", "T2"], 10, only({"T1": "file_clash"}))
        self.assertEqual(got["entries"], [("Stark", "T2")])
        self.assertEqual(got["skipped"], [("T1", ["file_clash"])])

    def test_all_failing_means_no_entry_and_a_shortfall(self):
        got = pickup_plan({"Stark": 9}, ["Stark"], ["T1"], 10, only({"T1": "claim"}))
        self.assertEqual(got["entries"], [])
        self.assertEqual(got["skipped"], [("T1", ["claim"])])
        self.assertEqual(len(got["shortfall"]), 1)


class Edges(unittest.TestCase):
    def test_empty_queue(self):
        got = pickup_plan({"Stark": 0}, ["Stark"], [], 10, ok)
        self.assertEqual(got["entries"], [])
        self.assertEqual(got["shortfall"], [("Stark", 0, 10, "the queue is empty")])

    def test_unknown_lead_is_not_checked_never_zero(self):
        got = pickup_plan({}, ["Stark"], ["T1"], 10, ok)
        self.assertEqual(got["entries"], [])
        self.assertEqual(got["shortfall"][0][0], "Stark")
        self.assertTrue(got["shortfall"][0][3].startswith("not checked"))

    def test_limit_0(self):
        got = pickup_plan({"Stark": 0}, ["Stark"], ["T1"], 0, ok)
        self.assertEqual(got, {"entries": [], "shortfall": [], "skipped": []})

    def test_a_check_that_raises_skips_the_ticket(self):
        def boom(t, l):
            raise ValueError("x")
        got = pickup_plan({"Stark": 9}, ["Stark"], ["T1"], 10, boom)
        self.assertEqual(got["entries"], [])
        self.assertEqual(got["skipped"][0][0], "T1")

    def test_leads_are_served_in_the_order_given(self):
        got = pickup_plan({"A": 9, "B": 9}, ["B", "A"], ["T1", "T2"], 10, ok)
        self.assertEqual(got["entries"], [("B", "T1"), ("A", "T2")])


if __name__ == "__main__":
    unittest.main()
