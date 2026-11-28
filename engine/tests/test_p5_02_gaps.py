"""P5-02 gap tests: the six entry checks. The first tests of the row are test_entry_* in test_p5_build.
These pin what those leave open: the exact "why" text of each check, the 7-day boundary, the order and the precedence of reasons when several checks fail, queue ranking
(release 1.3 before 1.10, ticket number as the last tie break), the owner rules (strip, case, 200 characters, NUL), and what the entry envelopes carry."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from tests.test_p5_build import entry_facts, T0, DAY, BASE  # noqa: E402


def whys(got):
    return [(x["check"], x["why"]) for x in got["failing"]]


class P502Gaps(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def check(self, **change):
        return self.build.entry_check(entry_facts(**change))

    def test_the_why_text_of_queue_order_and_dependencies_names_the_ticket_and_the_waits(self):
        got = self.check(queue=[{"id": "1713", "priority": "P0", "release": "1.4"}, {"id": "1712", "priority": "P1", "release": "1.4"}])
        self.assertEqual(whys(got), [("queue_order", "the top of the queue is 1713, not 1712")])
        got = self.check(depends_on=["1700", "1701", "1702"], merged=["1701"])
        self.assertEqual(whys(got), [("dependencies", "not merged yet: 1700, 1702")])
        self.assertEqual(whys(self.check(queue=[])), [("queue_order", "not checked: the queue was not read")])
        self.assertEqual(whys(self.check(merged=None)), [("dependencies", "not checked: the merged tickets were not read")])

    def test_a_dependency_given_as_a_number_matches_a_merged_ticket_given_as_text(self):
        self.assertEqual(self.check(depends_on=[1700], merged=["1700"])["result"], "pass")
        self.assertEqual(self.check(depends_on=["1700"], merged=[1700])["result"], "pass")

    def test_queue_order_puts_release_1_3_before_1_10_and_breaks_a_tie_by_ticket_number(self):
        q = [{"id": "1712", "priority": "P1", "release": "1.10"}, {"id": "1713", "priority": "P1", "release": "1.3"}]
        self.assertEqual(whys(self.check(release="1.10", queue=q)), [("queue_order", "the top of the queue is 1713, not 1712")])
        q = [{"id": "1712", "priority": "P1", "release": "1.3"}, {"id": "1713", "priority": "P1", "release": "1.10"}]
        self.assertEqual(self.check(release="1.3", queue=q)["result"], "pass")
        tie = [{"id": "1713", "priority": "P1", "release": "1.4"}, {"id": "1712", "priority": "P1", "release": "1.4"}, {"id": "99", "priority": "P1", "release": "1.4"}]
        self.assertEqual(whys(self.check(queue=tie)), [("queue_order", "the top of the queue is 99, not 1712")])
        self.assertEqual(self.check(queue=tie[:2])["result"], "pass")

    def test_queue_order_compares_ticket_numbers_as_numbers_and_ids_of_either_type_as_the_same_ticket(self):
        q = [{"id": 10, "priority": "P1", "release": "1.4"}, {"id": 9, "priority": "P1", "release": "1.4"}]
        self.assertEqual(whys(self.check(id=10, queue=q)), [("queue_order", "the top of the queue is 9, not 10")])
        self.assertEqual(self.check(id=9, queue=q)["result"], "pass")
        self.assertEqual(self.check(id="9", queue=q)["result"], "pass")
        q = [{"id": "10", "priority": "P1", "release": "1.4"}, {"id": "9", "priority": "P1", "release": "1.4"}]
        self.assertEqual(self.check(id=9, queue=q)["result"], "pass")

    def test_an_empty_merged_list_is_a_wait_for_every_dependency_and_a_merged_list_not_read_is_not_checked(self):
        self.assertEqual(whys(self.check(merged=[])), [("dependencies", "not merged yet: 1700")])
        self.assertEqual(whys(self.check(merged=None)), [("dependencies", "not checked: the merged tickets were not read")])
        self.assertEqual(self.check(depends_on=[], merged=[])["result"], "pass")

    def test_the_lint_not_run_text_joins_both_causes_with_a_semicolon_and_a_space(self):
        got = self.check(ready_since=T0 - 8 * DAY, files=["src/b.py", "src/a.py"], main_changed=["src/b.py", "src/a.py"], lint=None, in_flight=[])
        self.assertEqual(whys(got), [("freshness", "not checked: the Ready lint is due again (more than 7 days in Ready for Build; changed on main: src/a.py, src/b.py) and did not run")])

    def test_a_lower_priority_number_wins_even_over_an_older_release(self):
        q = [{"id": "1712", "priority": "P1", "release": "1.1"}, {"id": "1713", "priority": "P0", "release": "1.9"}]
        self.assertEqual(whys(self.check(queue=q)), [("queue_order", "the top of the queue is 1713, not 1712")])

    def test_file_clash_lists_every_shared_file_sorted_and_ignores_the_ticket_s_own_pr(self):
        got = self.check(files=["src/a.py", "src/c.py", "src/d.py"],
                         in_flight=[{"ticket": "1660", "files": ["src/c.py", "src/a.py"]}, {"ticket": "1650", "files": ["src/a.py", "x.py"]},
                                    {"ticket": "1712", "files": ["src/d.py"]}])
        self.assertEqual((got["result"], got["reason"]), ("fail", "clash"))
        self.assertEqual(whys(got), [("file_clash", "same files as a ticket in Build, QA or Ready to Merge: 1650: src/a.py; 1660: src/a.py; 1660: src/c.py")])

    def test_file_clash_with_no_open_pr_and_the_not_checked_texts_are_blocked_not_clash(self):
        self.assertEqual(self.check(in_flight=[])["result"], "pass")
        got = self.check(in_flight=None)
        self.assertEqual((got["reason"], whys(got)), ("blocked", [("file_clash", "not checked: the files of the open PRs were not read")]))
        got = self.check(files=[])
        self.assertEqual((got["reason"], whys(got)), ("blocked", [("file_clash", "not checked: the ticket names no files")]))

    def test_freshness_exactly_7_days_passes_and_one_second_more_asks_for_the_lint(self):
        self.assertEqual(self.check(ready_since=T0 - 7 * DAY)["result"], "pass")
        self.assertEqual(self.check(ready_since=T0)["result"], "pass")
        got = self.check(ready_since=T0 - 7 * DAY - 1, lint=None)
        self.assertEqual((got["reason"], whys(got)), ("blocked", [("freshness", "not checked: the Ready lint is due again (more than 7 days in Ready for Build) and did not run")]))
        got = self.check(ready_since=T0 - 7 * DAY - 1, lint=False)
        self.assertEqual((got["reason"], whys(got)), ("stale", [("freshness", "the Ready lint failed when run again (more than 7 days in Ready for Build)")]))

    def test_freshness_names_both_causes_and_the_changed_files_sorted_and_only_the_ticket_s_own(self):
        got = self.check(ready_since=T0 - 8 * DAY, files=["src/b.py", "src/a.py"], main_changed=["src/b.py", "src/z.py", "src/a.py"], lint=False, in_flight=[])
        self.assertEqual(whys(got), [("freshness", "the Ready lint failed when run again (more than 7 days in Ready for Build; changed on main: src/a.py, src/b.py)")])
        self.assertEqual(self.check(main_changed=["src/z.py"], lint=None)["result"], "pass")

    def test_freshness_a_lint_that_is_not_exactly_true_fails_and_a_future_ready_time_is_not_an_age(self):
        got = self.check(ready_since=T0 - 8 * DAY, lint="yes")
        self.assertEqual((got["result"], got["reason"], got["failing"][0]["check"]), ("fail", "stale", "freshness"))
        for bad in (T0 + 1, None, "yesterday"):
            got = self.check(ready_since=bad)
            self.assertEqual((got["reason"], got["failing"][0]["check"]), ("blocked", "freshness"), bad)
            self.assertIn("a Ready time ahead of now is not an age", got["failing"][0]["why"])
        got = self.check(main_changed=None)
        self.assertEqual((got["reason"], got["failing"][0]["check"]), ("blocked", "freshness"))

    def test_one_owner_strips_outer_spaces_keeps_case_and_counts_the_same_name_once(self):
        got = self.check(owners=["  Cap  ", "Cap"])
        self.assertEqual((got["result"], got["owner"]), ("pass", "Cap"))
        got = self.check(owners=["Cap", "cap"])
        self.assertEqual(whys(got), [("one_owner", "the claim names 2 owners, it must name one")])
        got = self.check(owners=["Cap", " "])
        self.assertEqual((got["result"], got["owner"]), ("pass", "Cap"))

    def test_one_owner_none_or_blank_names_zero_and_three_names_three(self):
        for owners in ([], None, ["", "  "]):
            self.assertEqual(whys(self.check(owners=owners)), [("one_owner", "the claim names 0 owners, it must name one")], owners)
        got = self.check(owners=["A", "B", "C"])
        self.assertEqual((got["reason"], whys(got)), ("blocked", [("one_owner", "the claim names 3 owners, it must name one")]))

    def test_one_owner_200_characters_pass_201_and_a_nul_or_a_non_text_name_fail_with_the_stored_text_reason(self):
        self.assertEqual(self.check(owners=["x" * 200])["result"], "pass")
        why = "the claim's owners are not a list of names (text that can be stored, at most 200 characters)"
        for owners in (["x" * 201], ["Ca\x00p"], [7], ["\ud800"], "Cap", {"a": 1}):
            got = self.check(owners=owners)
            self.assertEqual((got["result"], got["reason"], whys(got)), ("fail", "blocked", [("one_owner", why)]), repr(owners)[:30])
            self.assertNotIn("owner", got)

    def test_hash_match_fails_on_a_missing_hash_on_either_side_with_one_text(self):
        why = "the five-item section is not the one the Ready check recorded"
        for change in (dict(hash=""), dict(hash=None), dict(ready_hash=None), dict(hash=None, ready_hash=None), dict(hash="v1", ready_hash="V1")):
            got = self.check(**change)
            self.assertEqual((got["reason"], whys(got)), ("stale", [("hash_match", why)]), change)

    def test_several_failures_come_in_check_order_and_the_reason_is_stale_then_clash_then_blocked(self):
        got = self.check(owners=["A", "B"], hash="other", in_flight=[{"ticket": "1650", "files": ["src/a.py"]}], merged=[])
        self.assertEqual([x["check"] for x in got["failing"]], ["dependencies", "file_clash", "one_owner", "hash_match"])
        self.assertEqual(got["reason"], "stale")
        got = self.check(owners=["A", "B"], in_flight=[{"ticket": "1650", "files": ["src/a.py"]}], merged=[])
        self.assertEqual(([x["check"] for x in got["failing"]], got["reason"]), (["dependencies", "file_clash", "one_owner"], "clash"))
        got = self.check(owners=["A", "B"], merged=[])
        self.assertEqual(([x["check"] for x in got["failing"]], got["reason"]), (["dependencies", "one_owner"], "blocked"))

    def test_a_failure_has_no_owner_and_a_pass_has_no_reason_and_an_empty_failing_list(self):
        got = self.check(merged=[])
        self.assertNotIn("owner", got)
        got = self.check()
        self.assertEqual(got, {"result": "pass", "reason": None, "failing": [], "owner": "Cap"})

    def test_the_entry_envelope_ids_carry_the_ticket_and_the_second_and_a_pass_names_the_owner(self):
        got = self.check()
        envs = self.build.entry_envelopes("1712", got, main_sha=BASE, ts=T0 + 0.9)
        self.assertEqual([e["source_id"] for e in envs], [f"1712:entry:{T0}", f"1712:branch:{T0}"])
        self.assertEqual(envs[0]["event"], {"kind": "BUILD_ENTRY_CHECKED", "result": "pass", "failing": [], "owner": "Cap"})
        self.assertEqual((envs[0]["ticket"], envs[0]["source"], envs[0]["actor"], envs[0]["role"], envs[0]["ts"]), ("1712", "build", "engine", "Engine", T0))
        self.assertNotIn("reason", envs[0]["event"])

    def test_a_failed_entry_envelope_carries_the_reason_and_the_failing_list_and_no_owner(self):
        got = self.check(hash="other")
        envs = self.build.entry_envelopes("1712", got, main_sha=BASE, ts=T0)
        self.assertEqual(len(envs), 1)
        self.assertEqual(envs[0]["event"], {"kind": "BUILD_ENTRY_CHECKED", "result": "fail", "reason": "stale",
                                            "failing": [{"check": "hash_match", "why": "the five-item section is not the one the Ready check recorded"}]})
        self.assertEqual(envs[0]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
