"""Wanda P0 (WO-M85367): qa_tick says its NOT CHECKED rows only in the tick line (`QA tick (shadow): seen N, ..., not checked K: 1366 order; 2403 reads`), not as `NOT CHECKED: ticket N:` lines.
The 3-clean-dry gate (row 2424) did not see those, so a dry with named not-checked tickets beside checked ones stayed unclean and --apply was refused.
exit_tick_run.ticket_only_checked now also reads the names in the tick line; the whole-batch NOT CHECKED, a REFUSED, a count that does not match the names, and every seen ticket being named still keep the dry unclean."""
import os
import sys
import unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import exit_tick_run as E  # noqa: E402


def tick(seen, k, names):
    return "QA tick (shadow): seen %d, started 0, applied 0, not checked %d%s\n" % (seen, k, (": " + "; ".join(names)) if names else "")


class NamedInTheTickLine(unittest.TestCase):
    def test_two_named_tickets_beside_checked_ones_is_clean(self):
        self.assertTrue(E.ticket_only_checked(tick(5, 2, ["1366 order", "2403 reads"]) + "{\n}\n"))

    def test_the_same_ticket_named_for_two_steps_counts_once(self):
        self.assertTrue(E.ticket_only_checked(tick(3, 2, ["1366 order", "1366 reads"])))

    def test_named_in_the_line_and_a_ticket_not_checked_line_together(self):
        self.assertTrue(E.ticket_only_checked(tick(4, 1, ["1366 order"]) + "NOT CHECKED: ticket 2403: no facts for the ticket\n"))

    def test_every_seen_ticket_named_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked(tick(2, 2, ["1366 order", "2403 reads"])))

    def test_a_count_that_does_not_match_the_names_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked(tick(5, 3, ["1366 order", "2403 reads"])))
        self.assertFalse(E.ticket_only_checked(tick(5, 1, ["1366 order", "2403 reads"])))

    def test_a_name_that_is_not_ticket_and_step_is_not_clean(self):
        self.assertFalse(E.ticket_only_checked(tick(5, 1, ["the KV could not be read"])))
        self.assertFalse(E.ticket_only_checked(tick(5, 1, ["1366"])))

    def test_a_whole_batch_line_or_a_refused_line_beside_named_tickets_is_not_clean(self):
        t = tick(5, 1, ["1366 order"])
        self.assertFalse(E.ticket_only_checked(t + "NOT CHECKED: the KV rows could not be read (OSError)\n"))
        self.assertFalse(E.ticket_only_checked(t + "REFUSED: the head moved\n"))

    def test_no_not_checked_at_all_is_not_marked(self):
        self.assertFalse(E.ticket_only_checked(tick(5, 0, [])))


if __name__ == "__main__":
    unittest.main()
