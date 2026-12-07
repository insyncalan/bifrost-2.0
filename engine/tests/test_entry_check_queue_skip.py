"""Queue-order skip: the top of the queue is the first queue row that passes its OTHER entry gates (all but queue_order). A row that fails its own gate is skipped when finding the top
and still reports its own failure for itself. `queue_rows` is the ordered list of the facts of every queue row (same shape as the ticket's own facts)."""
import unittest

from bifrost import entry_check as e
from tests.test_w5_1b_entry_check import facts, why

CLASH = [{"ticket": "9", "stage": 3, "files": ["engine/bifrost/a.py"]}]


def row(t, **more):
    return facts(ticket=t, queue_top=None, **more)


class QueueSkip(unittest.TestCase):
    def test_a_ticket_behind_a_row_that_fails_its_own_gate_is_the_top(self):
        rows = [row("1419", busy=CLASH), row("1420")]
        got = e.entry_check(facts(ticket="1420", queue_rows=rows))
        self.assertEqual((got["result"], why(got, "queue_order")), ("pass", []))

    def test_the_blocked_top_row_still_fails_its_own_gate_and_is_no_pass(self):
        rows = [row("1419", busy=CLASH), row("1420")]
        got = e.entry_check(facts(ticket="1419", busy=CLASH, queue_rows=rows))
        self.assertEqual((got["result"], got["reason"], [x["check"] for x in got["failing"]]), ("fail", "clash", ["file_clash"]))

    def test_a_ticket_behind_a_passing_top_row_still_hears_who_is_top(self):
        rows = [row("1418"), row("1419", busy=CLASH), row("1420")]
        got = e.entry_check(facts(ticket="1420", queue_rows=rows))
        self.assertEqual(why(got, "queue_order"), ["the top of the queue is 1418, not this ticket"])

    def test_no_row_passing_its_gates_means_no_top_and_never_a_default_pass(self):
        rows = [row("1418", busy=CLASH), row("1419", busy=CLASH)]
        got = e.entry_check(facts(ticket="1420", queue_rows=rows))
        self.assertEqual(got["result"], "fail")
        self.assertIn("no row in the queue passes its gates", why(got, "queue_order")[0])
        self.assertEqual(e.entry_check(facts(ticket="1420", queue_rows=[]))["result"], "fail")

    def test_a_row_whose_gate_was_not_read_is_not_skipped_it_makes_the_top_not_checked(self):      # behaviour changed by row 2200: the unread row IS skipped, never picked, named NOT CHECKED
        rows = [row("1418", busy=None), row("1420")]      # 1418: file clash not read, nothing else failing; same files as 1420
        got = e.entry_check(facts(ticket="1420", queue_rows=rows))
        self.assertEqual(why(got, "queue_order"), [])
        self.assertEqual(got["not_checked_lines"], [e.NC + "queue row 1418 skipped, its gates were not read (file_clash)"])
        self.assertEqual((got["result"], got["reason"], [x["check"] for x in got["failing"]]), ("fail", "clash", ["file_clash"]))      # the shared file with the skipped row is a clash

    def test_a_row_with_a_real_failure_and_an_unread_gate_is_skipped(self):
        rows = [row("1418", busy=None, depends_on=[{"ticket": "1", "merged": False}]), row("1420")]
        self.assertEqual(why(e.entry_check(facts(ticket="1420", queue_rows=rows)), "queue_order"), [])

    def test_no_queue_rows_keeps_the_queue_top_fact(self):
        self.assertTrue(why(e.entry_check(facts(queue_top="1600")), "queue_order"))
        self.assertEqual(why(e.entry_check(facts()), "queue_order"), [])


class SkippedRecord(unittest.TestCase):
    """The skipped rows and their reasons are recorded on the result and on the event (Hawkeye READ #603)."""
    ROWS = [row("1", busy=CLASH), row("2"), row("3")]

    def skipped_of(self, t, **more):
        return e.entry_check(facts(ticket=t, queue_rows=self.ROWS, **more))

    def test_ticket_3_is_told_the_top_is_2_and_skipped_names_row_1_with_its_reason(self):
        got = self.skipped_of("3")
        self.assertEqual(why(got, "queue_order"), ["the top of the queue is 2, not this ticket"])
        self.assertEqual(got["skipped"], [{"ticket": "1", "failing": [{"check": "file_clash", "why": "same files as: 9 (engine/bifrost/a.py)"}]}])
        ev = e.build_event(got)
        self.assertEqual(ev["skipped"], got["skipped"])

    def test_ticket_2_passes_the_queue_gate_with_row_1_skipped(self):
        got = self.skipped_of("2")
        self.assertEqual((got["result"], why(got, "queue_order")), ("pass", []))
        self.assertEqual([s["ticket"] for s in got["skipped"]], ["1"])
        self.assertEqual(got["skipped"][0]["failing"][0]["check"], "file_clash")
        self.assertEqual(e.build_event(got)["skipped"], got["skipped"])

    def test_row_1_still_fails_with_its_own_reason_and_skips_nothing(self):
        got = self.skipped_of("1", busy=CLASH)
        self.assertEqual((got["result"], [x["check"] for x in got["failing"]], got["skipped"]), ("fail", ["file_clash"], []))
        self.assertEqual(e.build_event(got)["skipped"], [])

    def test_a_not_checked_row_is_never_in_skipped(self):
        rows = [row("1", busy=None), row("2")]
        got = e.entry_check(facts(ticket="2", queue_rows=rows))
        self.assertEqual(why(got, "queue_order"), [])      # row 2200: 1 is skipped, 2 is the top
        self.assertEqual(got["skipped"], [])
        self.assertEqual([u["ticket"] for u in got["unread_skipped"]], ["1"])

    def test_without_queue_rows_skipped_is_an_empty_list_on_result_and_event(self):
        got = e.entry_check(facts())
        self.assertEqual(got["skipped"], [])
        self.assertEqual(e.build_event(got)["skipped"], [])


if __name__ == "__main__":
    unittest.main()
