"""P6-08 gap tests: a Mac check never blocks (a macOS shard failure or not-run is recorded for filing, never blocks). Pins the edges the box tests leave open:
what the verdict lists, what it does not list, which head counts, the shard rules, the entry envelopes and the filing text. Real rules file, no clock waits."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A, B = "a" * 40, "b" * 40
FILING = {"release": "Tech Debt - Priority", "ledger_release": "none"}
NEED = {"read": True, "by_eye": False}


def res(check, result="pass", head=A, run=1, at="2026-11-27T02:00:00+04:00", **more):
    return dict({"kind": "QA_CHECK_RESULT", "check": check, "head": head, "result": result, "run_id": run, "finished_at": at}, **more)


class MacNeverBlocks(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa
        self.base = [res(c) for c in ("test_honesty", "scope", "ci", "read")]

    def verdict(self, extra, head=A, need=NEED, rules=None):
        return self.qa.verdict("1712", need, self.qa.results(self.base + extra), head, ts=T0, rules=rules)

    def test_a_mac_pass_lists_no_filing_and_mac_is_not_in_the_checks(self):
        env = self.verdict([res("mac", run=7)])
        self.assertEqual((env["event"]["kind"], env["event"]["tech_debt"], sorted(env["event"]["checks"])), ("QA_PASSED", [], ["ci", "read", "scope", "test_honesty"]))

    def test_a_mac_fail_is_filed_with_the_exact_release_text_and_the_pass_is_not_changed_in_its_checks(self):
        env = self.verdict([res("mac", "fail", run=7)])
        self.assertEqual(env["event"]["tech_debt"], [{"check": "mac", "result": "fail", **FILING}])
        self.assertNotIn("mac", env["event"]["checks"])
        self.assertEqual((env["result"], env["source_id"], env["head"]), ("pass", "1712:qa-passed:" + A, A))

    def test_a_cancelled_mac_run_is_filed_as_not_checked_and_still_passes(self):
        env = self.verdict([res("mac", "not checked")])
        self.assertEqual((env["event"]["kind"], env["event"]["tech_debt"]), ("QA_PASSED", [{"check": "mac", "result": "not checked", **FILING}]))

    def test_a_mac_fail_on_another_head_does_not_count_for_this_head(self):
        env = self.verdict([res("mac", "fail", head=B)])
        self.assertEqual(env["event"]["tech_debt"], [{"check": "mac", "result": "not run", **FILING}])
        self.assertIsNone(self.verdict([res("mac", "fail", head=B)], head=B))      # head B has no blocking results: still owed, the Mac fail does not make it QA_FAILED

    def test_a_mac_fail_does_not_decide_a_verdict_while_a_blocking_result_is_owed(self):
        got = self.qa.results([res(c) for c in ("test_honesty", "scope", "read")] + [res("mac", "fail")])
        self.assertIsNone(self.qa.verdict("1712", NEED, got, A, ts=T0))

    def test_a_blocking_fail_names_only_the_blocking_check_and_the_mac_fail_stays_out_of_it(self):
        env = self.verdict([res("mac", "fail"), res("ci", "fail", run=9)])
        self.assertEqual((env["event"]["kind"], env["event"]["failed"], sorted(env["event"]["checks"]), env["result"]),
                         ("QA_FAILED", ["ci"], ["ci", "read", "scope", "test_honesty"], "fail"))
        self.assertNotIn("tech_debt", env["event"])

    def test_the_newest_mac_run_wins_so_a_later_pass_clears_an_older_fail_of_the_same_shard(self):
        later = self.verdict([res("mac", "fail", run=1, at="2026-11-27T02:00:00+04:00", name="macOS shard 1"),
                              res("mac", "pass", run=2, at="2026-11-27T03:00:00+04:00", name="macOS shard 1")])
        self.assertEqual(later["event"]["tech_debt"], [])
        older = self.verdict([res("mac", "pass", run=1, at="2026-11-27T02:00:00+04:00", name="macOS shard 1"),
                              res("mac", "fail", run=2, at="2026-11-27T03:00:00+04:00", name="macOS shard 1")])
        self.assertEqual(older["event"]["tech_debt"][0]["result"], "fail")

    def test_a_cancelled_shard_next_to_a_passed_shard_is_filed_not_hidden(self):
        env = self.verdict([res("mac", "pass", name="macOS shard 1", run=1), res("mac", "not checked", name="macOS shard 2", run=2)])
        self.assertEqual(env["event"]["tech_debt"][0]["result"], "not checked")

    def test_the_filing_comes_from_the_rules_each_entry_sorted_and_a_pass_of_it_is_left_out(self):
        rules = dict(self.qa.load(), never_blocks={"zeta": {"release": "R1", "ledger_release": "L1"}, "mac": {"release": "R2", "ledger_release": "L2"},
                                                    "alpha": {"release": "R3", "ledger_release": "L3"}})
        env = self.verdict([res("alpha")], rules=rules)
        self.assertEqual(env["event"]["tech_debt"], [{"check": "mac", "result": "not run", "release": "R2", "ledger_release": "L2"},
                                                     {"check": "zeta", "result": "not run", "release": "R1", "ledger_release": "L1"}])

    def test_rules_without_a_never_blocks_table_are_refused_and_the_mac_must_not_be_in_the_blocking_list(self):
        rules = self.qa.load()
        for bad in (dict(rules, never_blocks=None), {k: v for k, v in rules.items() if k != "never_blocks"}, dict(rules, never_blocks=[])):
            with self.assertRaises(ValueError) as cm:
                self.qa.verdict("1712", NEED, {}, A, ts=T0, rules=bad)
            self.assertIn("never_blocks must be there", str(cm.exception))
        self.assertNotIn("mac", rules["blocking"])
        self.assertEqual(sorted(rules["never_blocks"]), ["mac"])

    def test_a_refused_head_makes_no_verdict_and_no_filing(self):
        self.assertIsNone(self.verdict([res("mac", "fail")], head="short"))

    def test_ci_and_scope_failing_together_are_both_named_in_the_order_of_the_blocking_list(self):
        env = self.verdict([res("ci", "fail", run=9), res("scope", "fail", run=8), res("mac", "fail")])
        want = [c for c in self.qa.load()["blocking"] if c in ("ci", "scope")]
        self.assertEqual(sorted(want), ["ci", "scope"])                          # the rules list holds both, so both must be named
        self.assertEqual((env["event"]["kind"], env["event"]["failed"], env["result"]), ("QA_FAILED", want, "fail"))
        self.assertEqual((env["event"]["checks"]["ci"], env["event"]["checks"]["scope"], env["event"]["checks"]["read"]), ("fail", "fail", "pass"))

    def test_a_head_that_is_not_a_full_sha_is_refused_in_every_form_while_the_full_sha_gives_a_verdict(self):
        extra = [res("mac", "fail")]
        control = self.verdict(extra, head=A)
        self.assertEqual((control["event"]["kind"], control["event"]["tech_debt"][0]["result"]), ("QA_PASSED", "fail"))   # the same results do give a verdict on the full sha
        for bad in ("", "short", "a" * 39, "a" * 41, "g" * 40, None):
            self.assertIsNone(self.verdict(extra, head=bad), repr(bad))           # LIMIT: with no results for such a head the verdict is None anyway, so this pins the refusal as an outcome, not the sha check itself

    def test_a_head_with_no_results_gets_no_verdict_whatever_another_head_holds(self):
        got = self.qa.results(self.base + [res("mac", "fail")])
        self.assertIsNone(self.qa.verdict("1712", NEED, got, B, ts=T0))
        self.assertIsNone(self.qa.verdict("1712", NEED, {}, A, ts=T0))

    def test_of_two_failed_shards_the_newest_is_the_one_filed_and_a_later_pass_of_another_shard_hides_neither(self):
        env = self.verdict([res("mac", "fail", name="macOS shard 1", run=1, at="2026-11-27T02:00:00+04:00", evidence="old"),
                            res("mac", "fail", name="macOS shard 2", run=2, at="2026-11-27T03:00:00+04:00", evidence="new"),
                            res("mac", "pass", name="macOS shard 3", run=3, at="2026-11-27T04:00:00+04:00")])
        self.assertEqual(env["event"]["tech_debt"], [{"check": "mac", "result": "fail", **FILING}])
        got = self.qa.results(self.base + [res("mac", "fail", name="macOS shard 1", run=1, at="2026-11-27T02:00:00+04:00", evidence="old"),
                                           res("mac", "fail", name="macOS shard 2", run=2, at="2026-11-27T03:00:00+04:00", evidence="new")])
        self.assertEqual(got[A]["mac"]["evidence"], "new")

    def test_the_rules_for_a_blocking_list_without_a_listed_check_are_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.qa.verdict("1712", NEED, {}, A, ts=T0, rules=dict(self.qa.load(), blocking=["test_honesty", "scope", "ci", "read"]))
        self.assertIn("blocking must list", str(cm.exception))

    def test_the_qa_passed_with_a_mac_fail_moves_the_engine_to_state_4(self):
        from bifrost import decider
        env = self.verdict([res("mac", "fail")])
        got = decider.decide({"state": "3", "work": "active", "done_check_failed": False}, dict(env["event"], type="QA_PASSED"))
        self.assertEqual(got["state"]["state"], "4")


class MacEntryAndLines(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa

    def entry(self, declared, lines=10, paths=("src/calc.py",)):
        return self.qa.entry("1712", declared, self.qa.computed(lines, list(paths)), head=A, ts=T0)

    def test_the_entry_starts_the_mac_check_last_and_not_blocking_whatever_the_ticket_needs(self):
        for declared, lines, paths in (({"size": "S", "risk": "none"}, 10, ["src/calc.py"]), ({"size": "L", "risk": "security"}, 900, ["src/auth.py", "a.html"])):
            got = self.entry(declared, lines, paths)
            starts = [e["event"] for e in got["envelopes"] if e["event"]["kind"] == "QA_CHECK_STARTED"]
            self.assertEqual((starts[-1]["check"], starts[-1]["blocking"]), ("mac", False))
            self.assertEqual([s["check"] for s in starts if not s["blocking"]], ["mac"])
            self.assertNotIn("mac", got["required"])
            self.assertEqual([e["source_id"] for e in got["envelopes"]][-1], "1712:start:mac:" + A)

    def test_a_collector_line_of_a_macos_shard_becomes_a_mac_result_with_its_exact_id(self):
        line = {"name": "CI_RESULT", "ticket": 1712, "head_sha": A, "check": "macOS shard 3", "run_id": 55, "result": "failure", "finished_at": "2026-11-27T10:01:00+04:00"}
        env = self.qa.ci_result(dict(line, result="fail"))
        self.assertEqual((env["event"]["check"], env["event"]["result"], env["source_id"], env["role"]), ("mac", "fail", "1712:result:mac:55", "CI"))
        self.assertEqual(self.qa.ci_result(dict(line, result="cancelled"))["event"]["result"], "not checked")
        self.assertEqual(self.qa.ci_result(dict(line, result="pass"))["event"]["result"], "pass")

    def test_a_check_name_that_only_contains_macos_or_differs_in_case_is_not_a_mac_result(self):
        line = {"name": "CI_RESULT", "ticket": 1712, "head_sha": A, "run_id": 55, "result": "fail", "finished_at": "2026-11-27T10:01:00+04:00"}
        for name in ("lint macOS", "macos shard 1", "MacOS", "mac"):
            self.assertIsNone(self.qa.ci_result(dict(line, check=name)), name)

    def test_the_mac_check_is_never_ordered_as_a_work_order(self):
        self.assertNotIn("mac", self.qa.load()["ordered"])
        self.assertNotIn("ci", self.qa.load()["ordered"])


if __name__ == "__main__":
    unittest.main()
