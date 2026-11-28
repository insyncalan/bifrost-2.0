"""P5-08 gap tests: the 3-round limit. The row's tests show the third failed round gives BUILD_ROUND_LIMIT_HIT once per build. This file pins what they leave
open: which events count as a round, which results do not, the exact limit (2 is none, 3 is it), the count the event carries, the whole envelope, and what
names the escalation (ticket and build, not time or count). Pure function round_limit, no ledger."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000


def fail(kind="BUILD_EXIT_CHECKED"):
    return {"kind": kind, "result": "fail"}


class RoundLimitGaps(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def limit(self, events, ticket="1712", build=T0, ts=T0):
        return self.build.round_limit(ticket, events, build=build, ts=ts)

    def test_the_limit_constant_is_three(self):
        self.assertEqual(self.build.ROUNDS, 3)

    def test_no_events_and_two_failures_are_not_the_limit(self):
        self.assertIsNone(self.limit([]))
        self.assertIsNone(self.limit([fail(), fail("PRE_CI_RECORDED")]))

    def test_three_failures_of_either_kind_in_any_mix_are_the_limit(self):
        for kinds in (["BUILD_EXIT_CHECKED"] * 3, ["PRE_CI_RECORDED"] * 3, ["PRE_CI_RECORDED", "BUILD_EXIT_CHECKED", "PRE_CI_RECORDED"]):
            env = self.limit([fail(k) for k in kinds])
            self.assertEqual(env["event"]["kind"], "BUILD_ROUND_LIMIT_HIT", kinds)

    def test_passed_rounds_do_not_count(self):
        events = [fail(), fail(), {"kind": "BUILD_EXIT_CHECKED", "result": "pass"}, {"kind": "PRE_CI_RECORDED", "result": "pass"}]
        self.assertIsNone(self.limit(events))

    def test_a_failure_of_another_kind_does_not_count(self):
        events = [fail(), fail(), fail("BUILD_ENTRY_CHECKED"), fail("QA_CHECK_RESULT"), fail("BRANCH_CREATED")]
        self.assertIsNone(self.limit(events))

    def test_an_event_with_no_result_or_another_result_word_does_not_count(self):
        events = [fail(), fail(), {"kind": "BUILD_EXIT_CHECKED"}, {"kind": "PRE_CI_RECORDED", "result": "failed"}, {"kind": "PRE_CI_RECORDED", "result": "FAIL"}]
        self.assertIsNone(self.limit(events))

    def test_the_event_carries_the_count_of_failed_rounds_not_three(self):
        self.assertEqual(self.limit([fail()] * 3)["event"]["rounds"], 3)
        self.assertEqual(self.limit([fail()] * 5)["event"]["rounds"], 5)
        mixed = [fail(), {"kind": "BUILD_EXIT_CHECKED", "result": "pass"}, fail(), fail("BUILD_ENTRY_CHECKED"), fail("PRE_CI_RECORDED"), fail()]
        self.assertEqual(self.limit(mixed)["event"]["rounds"], 4)

    def test_the_whole_envelope(self):
        env = self.limit([fail()] * 3, ticket="1712", build=7, ts=T0 + 5)
        self.assertEqual(env, {"ticket": "1712", "source": "build", "source_id": "1712:round-limit:7", "ts": T0 + 5, "actor": "engine", "role": "Engine",
                               "event": {"kind": "BUILD_ROUND_LIMIT_HIT", "rounds": 3, "to": ["Jarvis", "Wanda"]}})

    def test_the_ticket_is_a_string_and_the_time_a_whole_number(self):
        env = self.limit([fail()] * 3, ticket=1712, ts=float(T0) + 0.9)
        self.assertEqual((env["ticket"], env["source_id"], env["ts"]), ("1712", "1712:round-limit:%s" % T0, T0))
        self.assertIsInstance(env["ts"], int)

    def test_the_id_is_made_of_ticket_and_build_only(self):
        a = self.limit([fail()] * 3, ticket="1712", build=T0, ts=T0)
        later_more = self.limit([fail()] * 6, ticket="1712", build=T0, ts=T0 + 999)
        self.assertEqual(a["source_id"], later_more["source_id"])
        self.assertNotEqual(a["source_id"], self.limit([fail()] * 3, ticket="1713", build=T0)["source_id"])
        self.assertNotEqual(a["source_id"], self.limit([fail()] * 3, ticket="1712", build=T0 + 1)["source_id"])

    def test_the_input_events_are_not_changed(self):
        events = [fail(), fail(), fail()]
        before = [dict(e) for e in events]
        self.limit(events)
        self.assertEqual(events, before)

    def test_the_addressees_are_a_fresh_list_each_time(self):
        first = self.limit([fail()] * 3)
        first["event"]["to"].append("X")
        self.assertEqual(self.limit([fail()] * 3)["event"]["to"], ["Jarvis", "Wanda"])


if __name__ == "__main__":
    unittest.main()
