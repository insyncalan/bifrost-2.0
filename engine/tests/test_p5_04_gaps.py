"""P5-04 gap tests (build verify = pre-CI, at most 3 rounds). The row's first tests pin which check fails and the third-round count. They leave open:
the exact reason text of the pre_ci_green check (one per cause), the order of the failing checks, what pre_ci_record does with a bad file, and the
round counter's edges (what counts as a round, what does not, the limit constant, the escalation envelope's shape)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_p5_build import HEAD, OLD, T0, exit_facts  # noqa: E402


def fail(kind="BUILD_EXIT_CHECKED"):
    return {"kind": kind, "result": "fail"}


class PreCiReason(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def why(self, **change):
        got = self.build.exit_check(exit_facts(**change))
        return [(x["check"], x["why"]) for x in got["failing"]]

    def test_no_record_says_so(self):
        self.assertEqual(self.why(pre_ci=None), [("pre_ci_green", "no pre-CI record for this head")])
        self.assertEqual(self.why(pre_ci={}), [("pre_ci_green", "no pre-CI record for this head")])

    def test_record_of_another_head_names_its_first_eight(self):
        self.assertEqual(self.why(pre_ci={"head": OLD, "result": "pass"}), [("pre_ci_green", "the pre-CI record is of bbbbbbbb, an other head")])
        self.assertEqual(self.why(pre_ci={"head": None, "result": "pass"}), [("pre_ci_green", "the pre-CI record is of None, an other head")])

    def test_a_red_record_gives_its_result_in_the_reason(self):
        self.assertEqual(self.why(pre_ci={"head": HEAD, "result": "fail"}), [("pre_ci_green", "pre-CI on this head: fail")])
        self.assertEqual(self.why(pre_ci={"head": HEAD, "result": "error"}), [("pre_ci_green", "pre-CI on this head: error")])
        self.assertEqual(self.why(pre_ci={"head": HEAD}), [("pre_ci_green", "pre-CI on this head: None")])

    def test_only_the_exact_word_pass_is_green(self):
        for word in ("PASS", "passed", "pass ", "green", True):
            self.assertEqual(self.why(pre_ci={"head": HEAD, "result": word}), [("pre_ci_green", "pre-CI on this head: %s" % word)], word)

    def test_head_not_a_full_sha_is_not_checked_not_a_fail(self):
        short = HEAD[:12]
        got = self.why(head=short, ready_for_qa={"head": short, "pr": 2500, "ticket": "1712"}, pre_ci={"head": short, "result": "pass"}, scan={"head": short, "result": "clean"})
        self.assertIn(("pre_ci_green", "not checked: the head is not a full sha"), got)
        upper = "A" * 40                                                                          # a sha is lower-case hex
        got = self.why(head=upper, pre_ci={"head": upper, "result": "pass"})
        self.assertIn(("pre_ci_green", "not checked: the head is not a full sha"), got)

    def test_failing_checks_come_in_the_fixed_order_with_pre_ci_in_the_middle(self):
        got = self.build.exit_check(exit_facts(ready_for_qa=None, pre_ci=None, scan=None))
        self.assertEqual([x["check"] for x in got["failing"]], ["done_signal", "pre_ci_green", "scan_clean"])
        self.assertEqual(tuple(self.build.EXIT), ("done_signal", "named_tests_in_change", "tests_first", "pre_ci_green", "scan_clean"))

    def test_a_missing_pre_ci_does_not_hide_or_add_other_failures(self):
        got = self.build.exit_check(exit_facts(pre_ci=None))
        self.assertEqual((got["result"], len(got["failing"])), ("fail", 1))

    def test_a_bad_pre_ci_is_a_fail_envelope_with_the_reasons_inside(self):
        check = self.build.exit_check(exit_facts(pre_ci={"head": HEAD, "result": "fail"}))
        env = self.build.exit_envelope("1712", check, head=HEAD, ts=T0)
        self.assertEqual((env["event"]["kind"], env["event"]["result"], env["result"]), ("BUILD_EXIT_CHECKED", "fail", "fail"))
        self.assertEqual(env["event"]["failing"], [{"check": "pre_ci_green", "why": "pre-CI on this head: fail"}])


class PreCiRecordFile(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def test_a_bad_file_is_no_record(self):
        with tempfile.TemporaryDirectory() as d:
            for body in ("{not json", "", "[1, 2]", "null", '"text"'):
                Path(d, HEAD + ".json").write_text(body)
                self.assertIsNone(self.build.pre_ci_record(d, HEAD), body)

    def test_a_record_naming_another_head_in_this_heads_file_is_no_record(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, HEAD + ".json").write_text(json.dumps({"head": OLD, "result": "pass"}))
            self.assertIsNone(self.build.pre_ci_record(d, HEAD))

    def test_a_folder_that_is_not_there_and_a_non_sha_head_give_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(self.build.pre_ci_record(os.path.join(d, "nope"), HEAD))
            Path(d, "abc.json").write_text(json.dumps({"head": "abc", "result": "pass"}))
            self.assertIsNone(self.build.pre_ci_record(d, "abc"))
            self.assertIsNone(self.build.pre_ci_record(d, None))
            self.assertIsNone(self.build.pre_ci_record(d, HEAD.upper()))

    def test_a_red_record_is_returned_as_it_is_not_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, HEAD + ".json").write_text(json.dumps({"head": HEAD, "result": "fail", "note": "x"}))
            self.assertEqual(self.build.pre_ci_record(d, HEAD), {"head": HEAD, "result": "fail", "note": "x"})


class RoundLimit(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def test_the_limit_is_three(self):
        self.assertEqual(self.build.ROUNDS, 3)
        self.assertEqual(tuple(self.build.ROUND_KINDS), ("BUILD_EXIT_CHECKED", "PRE_CI_RECORDED"))

    def test_no_events_and_two_failures_are_under_the_limit(self):
        self.assertIsNone(self.build.round_limit("1712", [], build=T0, ts=T0))
        self.assertIsNone(self.build.round_limit("1712", [fail(), fail("PRE_CI_RECORDED")], build=T0, ts=T0))

    def test_exactly_three_failures_hit_it_with_the_count_three(self):
        env = self.build.round_limit("1712", [fail(), fail("PRE_CI_RECORDED"), fail()], build=T0, ts=T0)
        self.assertEqual(env["event"], {"kind": "BUILD_ROUND_LIMIT_HIT", "rounds": 3, "to": ["Jarvis", "Wanda"]})

    def test_two_pre_ci_failures_and_one_exit_failure_count_alike(self):
        env = self.build.round_limit("1712", [fail("PRE_CI_RECORDED"), fail("PRE_CI_RECORDED"), fail()], build=T0, ts=T0)
        self.assertEqual(env["event"]["rounds"], 3)

    def test_passes_other_kinds_and_a_missing_result_are_not_rounds(self):
        events = [fail(), fail(), {"kind": "BUILD_EXIT_CHECKED", "result": "pass"}, {"kind": "PRE_CI_RECORDED", "result": "pass"},
                  {"kind": "BRANCH_CREATED", "result": "fail"}, {"kind": "BUILD_EXIT_CHECKED"}, {"result": "fail"}, {"kind": "PRE_CI_RECORDED", "result": "error"}]
        self.assertIsNone(self.build.round_limit("1712", events, build=T0, ts=T0))

    def test_a_fifth_failure_reports_five_with_the_same_id(self):
        three = [fail()] * 3
        five = [fail()] * 5
        a = self.build.round_limit("1712", three, build=T0, ts=T0)
        b = self.build.round_limit("1712", five, build=T0, ts=T0)
        self.assertEqual((b["event"]["rounds"], b["source_id"]), (5, a["source_id"]))

    def test_envelope_fields_and_id_shape(self):
        env = self.build.round_limit(1712, [fail()] * 3, build=T0, ts=T0 + 7.9)
        self.assertEqual(env["source_id"], "1712:round-limit:%d" % T0)
        self.assertEqual((env["ticket"], env["source"], env["actor"], env["role"], env["ts"]), ("1712", "build", "engine", "Engine", T0 + 7))

    def test_the_id_is_per_ticket_as_well_as_per_build(self):
        a = self.build.round_limit("1712", [fail()] * 3, build=T0, ts=T0)
        b = self.build.round_limit("1713", [fail()] * 3, build=T0, ts=T0)
        self.assertNotEqual(a["source_id"], b["source_id"])

    def test_the_input_events_are_not_changed(self):
        events = [fail(), fail("PRE_CI_RECORDED"), fail()]
        before = json.dumps(events)
        self.build.round_limit("1712", events, build=T0, ts=T0)
        self.assertEqual(json.dumps(events), before)


if __name__ == "__main__":
    unittest.main()
