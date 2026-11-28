"""P5-09 gaps: the exit check refuses Ready for QA unless the signal is on this exact head and linked, the named tests are read and in the change, the base proof
is on the base sha, pre-CI is green on this head and the scan is clean on this head. Each refusal is pinned by check name AND reason text, with the facts of
test_p5_build (no GitHub, no clock, no sleep)."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
import test_p5_build as p5                                     # noqa: E402

HEAD, OLD, BASE = p5.HEAD, p5.OLD, p5.BASE
NC = "not checked: "


class ExitRefusals(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def refused(self, **change):
        got = self.build.exit_check(p5.exit_facts(**change))
        return got["result"], [(x["check"], x["why"]) for x in got["failing"]]

    def test_signal_on_another_head_names_that_head_in_eight_characters(self):
        self.assertEqual(self.refused(ready_for_qa={"head": OLD, "pr": 2500, "ticket": "1712"}),
                         ("fail", [("done_signal", "Ready for QA was given on bbbbbbbb, not on this head")]))

    def test_no_signal_says_the_pr_is_not_marked(self):
        self.assertEqual(self.refused(ready_for_qa=None), ("fail", [("done_signal", "the PR is not marked Ready for QA")]))

    def test_signal_without_a_pr_or_for_another_ticket_is_not_linked(self):
        linked = ("fail", [("done_signal", "the PR is not linked to the ticket")])
        self.assertEqual(self.refused(ready_for_qa={"head": HEAD, "pr": None, "ticket": "1712"}), linked)
        self.assertEqual(self.refused(ready_for_qa={"head": HEAD, "pr": 2500, "ticket": "9999"}), linked)
        self.assertEqual(self.refused(ready_for_qa={"head": HEAD, "pr": 2500}), linked)
        self.assertEqual(self.refused(ticket=1712, ready_for_qa={"head": HEAD, "pr": 2500, "ticket": "1712"}), ("pass", []))      # same ticket, int or text

    def test_a_short_head_is_not_checked_in_every_check_that_names_it(self):
        short = HEAD[:8]
        got = self.refused(head=short, ready_for_qa={"head": short, "pr": 2500, "ticket": "1712"}, pre_ci={"head": short, "result": "pass"},
                           scan={"head": short, "result": "clean"})
        self.assertEqual(got, ("fail", [("done_signal", NC + "the head is not a full sha"), ("pre_ci_green", NC + "the head is not a full sha"),
                                        ("scan_clean", NC + "no scan result for this head")]))

    def test_named_tests_unread_or_missing_from_the_change(self):
        self.assertEqual(self.refused(named_tests=[]), ("fail", [("named_tests_in_change", NC + "the ticket's named tests were not read"),
                                                                 ("tests_first", NC + "the named tests were not run on the base sha")]))
        named = p5.exit_facts()["named_tests"]
        self.assertEqual(self.refused(tests_in_change=named[:1]), ("fail", [("named_tests_in_change", "not in the change: " + named[1])]))

    def test_tests_first_proof_missing_on_another_sha_or_with_no_base(self):
        named = p5.exit_facts()["named_tests"]
        self.assertEqual(self.refused(base_run=None), ("fail", [("tests_first", NC + "the named tests were not run on the base sha")]))
        self.assertEqual(self.refused(base_sha=None), ("fail", [("tests_first", NC + "the base sha is not known")]))
        self.assertEqual(self.refused(base_run={"sha": OLD, "results": {t: "fail" for t in named}}),
                         ("fail", [("tests_first", "the proof ran on bbbbbbbb, not on the base cccccccc")]))
        self.assertEqual(self.refused(base_run={"sha": BASE, "results": {named[0]: "pass", named[1]: "fail"}}),
                         ("fail", [("tests_first", "pass on the base already: " + named[0])]))
        self.assertEqual(self.refused(base_run={"sha": BASE, "results": {named[0]: "fail"}}),
                         ("fail", [("tests_first", NC + "no result on the base for: " + named[1])]))

    def test_pre_ci_refusals_carry_their_reason(self):
        self.assertEqual(self.refused(pre_ci=None), ("fail", [("pre_ci_green", "no pre-CI record for this head")]))
        self.assertEqual(self.refused(pre_ci={"head": OLD, "result": "pass"}), ("fail", [("pre_ci_green", "the pre-CI record is of bbbbbbbb, an other head")]))
        self.assertEqual(self.refused(pre_ci={"head": HEAD, "result": "fail"}), ("fail", [("pre_ci_green", "pre-CI on this head: fail")]))
        self.assertEqual(self.refused(pre_ci={"head": HEAD, "result": "pass"}), ("pass", []))

    def test_scan_refusals_carry_their_reason(self):
        self.assertEqual(self.refused(scan=None), ("fail", [("scan_clean", NC + "no scan result for this head")]))
        self.assertEqual(self.refused(scan={"head": OLD, "result": "clean"}), ("fail", [("scan_clean", NC + "no scan result for this head")]))
        self.assertEqual(self.refused(scan={"head": HEAD, "result": "2 findings"}), ("fail", [("scan_clean", "the scan: 2 findings")]))

    def test_pre_ci_error_and_any_other_result_than_pass_are_refused_with_the_result_in_the_reason(self):
        self.assertEqual(self.refused(pre_ci={"head": HEAD, "result": "error"}), ("fail", [("pre_ci_green", "pre-CI on this head: error")]))
        self.assertEqual(self.refused(pre_ci={"head": HEAD, "result": "running"}), ("fail", [("pre_ci_green", "pre-CI on this head: running")]))
        self.assertEqual(self.refused(pre_ci={"head": HEAD}), ("fail", [("pre_ci_green", "pre-CI on this head: None")]))
        self.assertEqual(self.refused(pre_ci={"head": HEAD, "result": "PASS"}), ("fail", [("pre_ci_green", "pre-CI on this head: PASS")]))

    def test_scan_error_and_any_other_result_than_clean_are_refused_with_the_result_in_the_reason(self):
        self.assertEqual(self.refused(scan={"head": HEAD, "result": "error"}), ("fail", [("scan_clean", "the scan: error")]))
        self.assertEqual(self.refused(scan={"head": HEAD, "result": "pass"}), ("fail", [("scan_clean", "the scan: pass")]))
        self.assertEqual(self.refused(scan={"head": HEAD}), ("fail", [("scan_clean", "the scan: None")]))

    def test_an_error_on_the_base_counts_as_a_test_that_does_not_pass_there(self):
        named = p5.exit_facts()["named_tests"]
        self.assertEqual(self.refused(base_run={"sha": BASE, "results": {t: "error" for t in named}}), ("pass", []))
        self.assertEqual(self.refused(base_run={"sha": BASE, "results": {named[0]: "error", named[1]: "pass"}}),
                         ("fail", [("tests_first", "pass on the base already: " + named[1])]))
        self.assertEqual(self.refused(base_run={"sha": BASE, "results": {named[0]: "error", named[1]: "skipped"}}),
                         ("fail", [("tests_first", NC + "no result on the base for: " + named[1])]))

    def test_every_failing_check_is_listed_together_and_the_envelope_carries_the_refusal(self):
        got = self.build.exit_check(p5.exit_facts(ready_for_qa=None, pre_ci=None, scan=None))
        self.assertEqual([x["check"] for x in got["failing"]], ["done_signal", "pre_ci_green", "scan_clean"])
        env = self.build.exit_envelope("1712", got, head=HEAD, ts=p5.T0)
        self.assertEqual((env["event"]["kind"], env["event"]["result"], env["result"], env["event"]["failing"]), ("BUILD_EXIT_CHECKED", "fail", "fail", got["failing"]))
        self.assertEqual(env["source_id"], f"1712:exit:{HEAD}:{p5.T0}")


if __name__ == "__main__":
    unittest.main()
