"""Plan item 4 (Wanda's order 24-11): the loop in the MACHINE: a counter per loop in the context, an escalated state that holds the stage, an event when the cap is hit,
LOOP_RESOLVED by a named role. Each loop reads its cap from the gate file (item 3). HOSTILE: 'a loop never passes its cap' over seeded random event streams.
LIMIT: these tests pin what the machine does with the facts it is given; they do not judge whether a red run's `cause` string is a good cause (that comes from CI)."""
import copy
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XEngine, XT  # noqa: E402


def red(t, cause="timeout", name=None):
    t.do("CI", {"kind": "CHECK_RED", "name": name or REQ[0], "head": t.s["pr"]["head"], "cause": cause})


class StageThree(unittest.TestCase):
    def test_three_red_runs_on_the_same_cause_escalate_and_hold_the_stage(self):
        t = XT(3)
        red(t); red(t)
        self.assertIsNone(t.s["loops"]["3"]["escalated"])
        red(t)
        e = t.s["loops"]["3"]["escalated"]
        self.assertEqual((e["to"], e["at_attempt"], e["key"]), ("Head", 3, "timeout"))
        self.assertEqual(t.stage, 3)
        self.assertIn("escalated to Head after 3 attempts", t.s["blocked_by"])

    def test_extra_failures_after_the_cap_are_counted_as_overruns_never_lost(self):
        t = XT(3)
        for _ in range(6):
            red(t)
        lp = t.s["loops"]["3"]
        self.assertEqual((lp["attempts"], lp["overruns"]), ({"timeout": 3}, 3))          # saturated at the cap; the other three failures are still facts
        self.assertEqual(t.s["loops"]["3"]["escalated"]["at_attempt"], 3)                # and the escalation was not repeated or moved

    def test_a_different_cause_does_not_add_to_the_count(self):
        t = XT(3)
        for c in ("timeout", "lint", "timeout", "lint"):
            red(t, c)
        self.assertEqual(t.s["loops"]["3"]["attempts"], {"timeout": 2, "lint": 2})
        self.assertIsNone(t.s["loops"]["3"]["escalated"])

    def test_the_stage_cannot_advance_while_escalated_even_with_all_the_evidence(self):
        t = XT(3)
        red(t); red(t); red(t)
        t.green(t.s["pr"]["head"])                                      # every required check green on the head: the gate would open
        self.assertEqual(t.stage, 3)
        self.assertIn("escalated", t.s["blocked_by"])

    def test_the_lead_resolves_it_with_a_reason_and_the_count_starts_again(self):
        t = XT(3)
        red(t); red(t); red(t)
        t.do("FDE", {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "the cause is a slow runner: named to the Head"})
        self.assertIsNone(t.s["loops"]["3"]["escalated"])
        self.assertEqual(t.s["loops"]["3"]["attempts"], {})
        self.assertEqual(t.s["loops"]["3"]["resolved"][0]["by"], "FDE")
        t.green(t.s["pr"]["head"])
        self.assertEqual(t.stage, 4)                                    # nothing holds it now

    def test_only_a_named_role_resolves_and_a_reason_is_needed(self):
        t = XT(3)
        red(t); red(t); red(t)
        self.assertIn("may resolve", t.refused("Head", {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "x"}))       # the file says FDE resolves stage 3
        self.assertIn("may be signed", t.refused("CI", {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "x"}))       # CI is not even a role that may send it
        self.assertIn("reason", t.refused("FDE", {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "  "}))
        self.assertIn("nothing to resolve", t.refused("FDE", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "x"}))
        self.assertIsNotNone(t.s["loops"]["3"]["escalated"])


class OtherStages(unittest.TestCase):
    def test_stage_0_two_review_corrections_go_to_wanda_and_hold(self):
        t = XT()
        t.do("FDE", {"kind": "REVIEW_CHANGES"}); t.do("Product Manager", {"kind": "REVIEW_CHANGES"})
        self.assertEqual(t.s["loops"]["0"]["escalated"]["to"], "wanda")
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": t.s["body_hash"], "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": t.s["body_hash"]})
        self.assertEqual(t.stage, 0)                                    # the stamp is there; the loop holds the row
        self.assertIn("only", t.refused("Product Manager", {"kind": "LOOP_RESOLVED", "stage": 0, "reason": "x"}))
        t.do("wanda", {"kind": "LOOP_RESOLVED", "stage": 0, "reason": "ticket reworded and stamped"})
        self.assertEqual(t.stage, 1)

    def test_stage_2_two_chases_escalate_to_the_head_who_moves_it_back(self):
        t = XT(2)
        for _ in (1, 2):
            t.ts += 2 * 3600                                            # RR:133, Q13: the machine takes a chase at 2 h and the next 2 h later
            t.do("Scheduler", {"kind": "CHASE"})
        self.assertEqual(t.s["loops"]["2"]["escalated"]["to"], "Head")
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual(t.stage, 2)                                    # never advances while escalated
        self.assertIn("escalated to Head", t.s["blocked_by"])

    def test_a_chase_is_only_for_a_ticket_in_building_and_only_the_scheduler_sends_it(self):
        self.assertIn("Building", XT(3).refused("Scheduler", {"kind": "CHASE"}))
        self.assertIn("may be signed", XT(2).refused("FDE", {"kind": "CHASE"}))

    def test_stage_4_two_changes_rounds_go_to_wanda(self):
        t = XT(4)
        for n in (1, 2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{n}", "points": ["AP1"]})
        self.assertEqual(t.s["loops"]["4"]["escalated"]["to"], "wanda")
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-3", "points": list(POINTS)})
        self.assertEqual(t.stage, 4)                                    # an approve cannot lift it: a role resolves it

    def test_a_pure_merge_of_main_and_a_real_new_head_both_keep_the_stage_4_count(self):
        t = XT(4)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-1", "points": ["AP1"]})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual(t.s["loops"]["4"]["attempts"], {"_": 1})
        t.do("CI", {"kind": "NEW_COMMIT", "head": "c" * 40, "size": 50})        # a real new head: the scan is void; the ticket waits at 4 (R5a, ALAN 25-11 12:47; it left stage 4 downward)
        self.assertEqual((t.stage, t.s["ci_scan"]), (4, None))
        self.assertEqual(t.s["loops"]["4"]["attempts"], {"_": 1})
        t.do("FDE", {"kind": "POINT_MAP_CHANGED"})                              # and downward: kept until the row reaches 5 (Wanda 25-11 00:58; it was reset)
        self.assertLess(t.stage, 4)
        self.assertEqual(t.s["loops"]["4"]["attempts"], {"_": 1})

    def test_stage_5_merge_refused_twice_escalates_to_the_head_and_blocks_the_merge(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED"}); t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertEqual(t.s["loops"]["5"]["escalated"]["to"], "Head")
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "m"}))          # (this line asserted nothing before: it looked for words it had itself added)
        self.assertIn("Ready to merge", t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))          # held until the Head resolves it
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 5, "reason": "diagnosed: main CI was red, now green"})
        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))

    def test_stage_6_a_shard_failure_escalates_at_once_and_holds_nothing(self):
        t = XT(7)
        self.assertEqual(t.stage, 6)
        t.do("CI", {"kind": "SHARD_FAILED"})
        self.assertEqual(t.s["loops"]["6"]["escalated"]["at_attempt"], 1)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(t.stage, 7)                                            # ruling 7 (M18865, 25-11): macOS never blocks; it was held at 6
        self.assertIsNotNone(t.s["loops"]["6"]["escalated"])                    # and the escalation is still open
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 6, "reason": "P0 row filed in 1.3"})
        self.assertEqual(t.stage, 7)

    def test_the_queue_stage_records_its_counted_events_and_never_escalates_or_holds(self):
        t = XT(1)
        for _ in range(12):
            t.do("Scheduler", {"kind": "BALANCE_COUNT"})
        self.assertEqual(t.s["loops"]["1"]["attempts"], {"_": 12})
        self.assertIsNone(t.s["loops"]["1"]["escalated"])
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        self.assertEqual(t.stage, 2)

    def test_leaving_the_stage_downward_keeps_the_escalation_and_starts_the_count_again(self):
        """Ruling Q5 (firm, 25-11 02:34), was: drops the loop. Stage 3's count without an escalation is kept until 4 (Q10)."""
        t = XT(3)
        red(t); red(t); red(t)
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual((t.stage, t.s["loops"]["3"]["escalated"]["to"], t.s["loops"]["3"]["overruns"]), (2, "Head", 0))
        t = XT(3)
        red(t); red(t)
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual((t.stage, list(t.s["loops"]["3"]["attempts"].values())), (2, [2]))
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual((t.stage, t.s["loops"]), (2, {}))                # an unescalated count of a stage with no keep_until is fresh


class CapComesFromTheFile(unittest.TestCase):
    def test_changing_the_cap_in_a_copy_of_the_file_changes_when_the_machine_escalates(self):
        with tempfile.TemporaryDirectory() as tmp:
            for g, rs in rulesets.load_all().items():
                rs = copy.deepcopy(rs)
                if g == "PT_MAP_CI":
                    rs["loop"]["cap"] = 5
                (Path(tmp) / f"{g}.json").write_text(json.dumps(rs))
            x = XEngine(rulesets_dir=Path(tmp))
            self.addCleanup(x.close)
            t = XT(3, engine=x)
            for _ in range(4):
                red(t)
            self.assertIsNone(t.s["loops"]["3"]["escalated"])           # the real file escalates at 3; this copy at 5
            red(t)
            self.assertEqual(t.s["loops"]["3"]["escalated"]["at_attempt"], 5)

    def test_a_gate_file_with_no_loop_block_makes_that_stage_a_plain_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            for g, rs in rulesets.load_all().items():
                rs = copy.deepcopy(rs)
                if g == "PT_MAP_CI":
                    rs.pop("loop")
                (Path(tmp) / f"{g}.json").write_text(json.dumps(rs))
            x = XEngine(rulesets_dir=Path(tmp))
            self.addCleanup(x.close)
            t = XT(3, engine=x)
            for _ in range(6):
                red(t)
            self.assertNotIn("3", t.s["loops"])


class Hostile(unittest.TestCase):
    CAPS = {"0": 2, "2": 2, "3": 3, "4": 2, "5": 2, "6": 1}

    def stream(self, seed):
        rnd = random.Random(seed)
        t = XT(rnd.choice([0, 2, 3, 4, 6, 7]))
        head = lambda: t.s["pr"]["head"] if t.s["pr"] else H1
        kinds = [
            ("CI", lambda: {"kind": "CHECK_RED", "name": rnd.choice(REQ), "head": head(), "cause": rnd.choice(["a", "b", "c"])}),
            ("CI", lambda: {"kind": "CHECK_GREEN", "name": rnd.choice(REQ + ["Scan"]), "head": head()}),
            ("FDE", lambda: {"kind": "READ_CHANGES", "head": head(), "actor": f"reader-{rnd.randint(1, 4)}", "points": ["AP1"]}),
            ("FDE", lambda: {"kind": "READ_APPROVE", "head": head(), "actor": f"reader-{rnd.randint(1, 4)}", "points": list(POINTS)}),
            ("FDE", lambda: {"kind": "REVIEW_CHANGES"}), ("Scheduler", lambda: {"kind": "CHASE"}), ("Head", lambda: {"kind": "MERGE_REFUSED"}),
            ("CI", lambda: {"kind": "SHARD_FAILED"}), ("CI", lambda: {"kind": "MERGE_STATE", "state": rnd.choice(["clean", "dirty"])}),
            ("CI", lambda: {"kind": "NEW_COMMIT", "head": rnd.choice([H1, H2]), "pure_merge_of_main": True}),
            ("Head", lambda: {"kind": "MERGED", "head": head(), "merge_sha": "m" * 40}),
            ("Scheduler", lambda: {"kind": "BALANCE_COUNT"}),
        ]
        for _ in range(60):
            if rnd.random() < 0.08:
                role = rnd.choice(["FDE", "Product Manager", "Head", "CI", "wanda"])
                ev = {"kind": "LOOP_RESOLVED", "stage": rnd.choice([0, 2, 3, 4, 5, 6]), "reason": "r"}
            else:
                role, make = rnd.choice(kinds)
                ev = make()
            if ev["kind"] == "CHASE":
                t.ts += 2 * 3600                                        # RR:133, Q13: earlier ones are refused and the stage 2 loop would never be reached
            t.refused(role, ev)                                         # applies the event when it is accepted, returns the reason when not (the helper's contract)
            yield t

    def test_a_loop_never_passes_its_cap_over_300_seeded_random_streams(self):
        fired = 0
        for seed in range(300):
            for t in self.stream(seed):
                for st, lp in t.s["loops"].items():
                    cap = self.CAPS.get(st)
                    if cap is None:
                        continue
                    self.assertTrue(all(n <= cap for n in lp["attempts"].values()), (seed, st, lp))                 # I1
                    if lp["escalated"]:
                        fired += 1
                        st == "6" or self.assertLessEqual(t.stage, int(st), (seed, st, lp, t.stage))     # I2: held at the loop's stage, never past it (stage 4's outlives a drop, 25-11 00:58)
                        self.assertIn(lp["escalated"]["to"], ("Head", "wanda"))
                        self.assertEqual(lp["escalated"]["visible_to"], ["wanda"])
                        if t.stage == int(st) and st != "6":                                                     # 6 escalates and holds nothing (ruling 7)
                            self.assertIn("escalated to", t.s["blocked_by"])
        self.assertGreater(fired, 50)                                                                               # the streams really reach the cap

    def test_nothing_that_is_not_a_resolution_clears_an_escalation(self):
        for seed in range(100):
            was, n = {}, 0
            for t in self.stream(seed):
                new, n = t.log[n:], len(t.log)
                for st, had in was.items():
                    lp = t.s["loops"].get(st)
                    if lp is not None and lp["escalated"]:
                        continue
                    ev = new[-1][1] if new else {}                                          # an escalation went away: only by a LOOP_RESOLVED of that stage, with one more entry in `resolved` (Lang F03)
                    self.assertEqual((ev.get("kind"), str(ev.get("stage"))), ("LOOP_RESOLVED", st), (seed, st, lp))
                    self.assertEqual(len(lp["resolved"]), had + 1, (seed, st))
                was = {st: len(lp["resolved"]) for st, lp in t.s["loops"].items() if lp["escalated"]}

    def test_a_stored_snapshot_and_a_replay_from_event_zero_give_the_same_counters(self):
        t = XT(3)
        red(t); red(t); red(t)
        stored = json.loads(json.dumps(t._st))
        ev = {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "named"}
        a = XE.decide(stored, "FDE", ev, t.ts + 60)
        b = XE.decide(json.loads(json.dumps(stored)), "FDE", ev, t.ts + 60)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        replay = XT()
        for by, e, ts in t.log[1:]:
            replay._st = XE.decide(replay._st, by, e, ts)
        self.assertEqual(replay.s["loops"], t.s["loops"])


if __name__ == "__main__":
    unittest.main()
