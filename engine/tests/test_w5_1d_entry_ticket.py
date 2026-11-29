"""W5-1d: the entry check also refuses a ticket whose own facts are bad: the ready lint failed, the REVIEW stamp is stale or missing, no named tests, or a file the ticket adds is already on main. A fact not gathered is "not checked", never a pass."""
import unittest

from bifrost import entry_check as e
from tests.test_w5_1b_entry_check import facts, why


class Ticket(unittest.TestCase):
    def test_a_ticket_with_clean_lint_current_stamp_tests_and_new_files_passes(self):
        self.assertEqual(e.entry_check(facts())["result"], "pass")

    def test_a_lint_fail_is_refused_with_its_codes(self):
        got = e.entry_check(facts(lint={"pass": False, "codes": ["CASES_COUNT", "RISK"]}))
        self.assertEqual((got["result"], got["reason"], why(got, "lint")), ("fail", "blocked", ["the ready lint failed: CASES_COUNT, RISK"]))

    def test_no_lint_fact_or_a_malformed_one_is_not_checked(self):
        for bad in (None, "ok", {"codes": []}, {"pass": "yes"}):
            self.assertTrue(why(e.entry_check(facts(lint=bad)), "lint")[0].startswith(e.NC), bad)

    def test_a_stale_or_missing_review_stamp_is_refused(self):
        self.assertTrue(why(e.entry_check(facts(stamp="stale")), "review_stamp")[0].startswith("the REVIEW stamp is stale"))
        self.assertTrue(why(e.entry_check(facts(stamp="none")), "review_stamp")[0].startswith("no REVIEW stamp"))
        self.assertTrue(why(e.entry_check(facts(stamp=None)), "review_stamp")[0].startswith(e.NC))
        self.assertTrue(why(e.entry_check(facts(stamp="fresh")), "review_stamp")[0].startswith(e.NC))

    def test_a_ticket_with_no_named_tests_is_refused(self):
        self.assertEqual(why(e.entry_check(facts(tests=[])), "named_tests"), ["the ticket names no tests"])
        self.assertEqual(why(e.entry_check(facts(tests=["", None])), "named_tests"), ["the ticket names no tests"])
        self.assertTrue(why(e.entry_check(facts(tests=None)), "named_tests")[0].startswith(e.NC))

    def test_a_file_the_ticket_adds_that_is_already_on_main_is_refused(self):
        got = e.entry_check(facts(already_on_main=["engine/bifrost/a.py", "x.py"]))
        self.assertEqual((got["result"], got["reason"], why(got, "files_on_main")), ("fail", "blocked", ["already on main: engine/bifrost/a.py, x.py"]))
        self.assertTrue(why(e.entry_check(facts(already_on_main=None)), "files_on_main")[0].startswith(e.NC))

    def test_each_refusal_keeps_the_ticket_in_ready_for_build_with_reason_blocked(self):
        for k, v in (("lint", {"pass": False, "codes": []}), ("stamp", "stale"), ("tests", []), ("already_on_main", ["a"])):
            ev = e.build_event(e.entry_check(facts(**{k: v})))
            self.assertEqual((ev["result"], ev["reason"]), ("fail", "blocked"), k)
