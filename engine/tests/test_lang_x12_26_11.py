"""26-11, Lang: the two evidence tests that plan box X.12 asks for and that the tick read at 6b2bbf9 found missing
(leads/Lang-tick-X.12-6b2bbf9-26-11.md, "What would close it" 1-3). Engine level (XT); scratch state only.

Box (docs/bifrost-2.0-build-plan-24-11.md:189): "Evidence: tests that a hold or a wait neither adds to nor resets a counter and that a stage
move keeps hold and waiting_on." Design 10.5 (docs/bifrost-stage-review-rules-design-23-11.md:126) names the counters: chases, CHANGES rounds,
red runs, head moves, merge refusals.

G4: a hold or a wait, set and cleared, leaves the head-move and merge-refusal count unchanged: flags.back_to_4_from_5 (core.mjs:320, :328) and
    loops["5"]. Shown on the count itself and on its effect: the SECOND return from Ready to merge still escalates to the Head after the cycle.
    Kills mutant G4 (CLEAR_HOLD deletes flags.back_to_4_from_5), which survived the whole suite (2121 tests) at 6b2bbf9.
H3: a waiting row that moves UP (2->3->4->5) keeps waiting_on (the same record) and work_state "waiting_on". Only a hold freezes a row (DR16);
    a wait does not. Kills mutant H3 (an upward stage move drops waiting_on), which survived the whole suite at 6b2bbf9.
E (optional): EVIDENCE_EVENTS pinned against a FIXED set (core.mjs:255). PROVISIONAL, ALAN: N1 is open (what counts as evidence; ACTIVITY's
    `what`). The box does not list the evidence events; the set below is the one built at 6b2bbf9, not a ruling. Kills mutant E4 (READ_APPROVE
    is not evidence). If N1 changes the set, change EXPECTED_EVIDENCE here, not the code to fit it.
Expected on 6b2bbf9: all green."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, H3, POINTS, XT  # noqa: E402

XDIR = Path(__file__).resolve().parent.parent / "xstate"


def hold(t):
    t.do("Head", {"kind": "SET_HOLD", "why": "waiting for the customer", "release_condition": "the customer answers"})


def unhold(t):
    t.do("Head", {"kind": "CLEAR_HOLD", "reason": "the customer answered"})


def wait(t):
    t.do("Head", {"kind": "SET_WAITING_ON", "target": "#1602", "since": t.ts, "set_by": "Head"})


def unwait(t):
    t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "#1602 merged"})


CYCLES = {
    "hold": lambda t: (hold(t), unhold(t)),
    "wait": lambda t: (wait(t), unwait(t)),
    "hold and wait": lambda t: (hold(t), wait(t), unhold(t), unwait(t)),
    "hold and wait, hold cleared last": lambda t: (wait(t), hold(t), unwait(t), unhold(t)),
}


def counters(t):
    return t.stage, t.s["flags"].get("back_to_4_from_5"), json.dumps(t.s["loops"].get("5"), sort_keys=True)


def back_to_five(t, head):
    """From In reads (4) on `head`, up to Ready to merge (5) again: scan, checks, a read."""
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    t.green(head)
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})


class AHoldOrAWaitLeavesTheHeadMoveCount(unittest.TestCase):
    """G4: flags.back_to_4_from_5 (head moves, merge refusals counted with them) and loops["5"] are untouched by a hold or a wait."""

    def test_one_return_then_a_cycle_keeps_the_count(self):
        for name, cycle in CYCLES.items():
            with self.subTest(cycle=name):
                t = XT(6)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})            # a push at Ready to merge: the first return
                before = counters(t)
                self.assertEqual(before[:2], (4, 1))
                cycle(t)
                self.assertEqual(counters(t), before)
                self.assertIsNone(t.s["held"])
                self.assertIsNone(t.s["waiting_on"])

    def test_the_second_return_still_escalates_after_a_cycle(self):
        for name, cycle in CYCLES.items():
            with self.subTest(cycle=name):
                t = XT(6)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
                cycle(t)
                self.assertIsNone(t.s["flags"].get("escalated"))
                back_to_five(t, H2)
                self.assertEqual(t.stage, 5)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 5})            # the second return
                self.assertEqual(t.stage, 4)
                self.assertEqual(t.s["flags"].get("back_to_4_from_5"), 2)
                esc = t.s["flags"].get("escalated")
                self.assertIsNotNone(esc, "the second return from Ready to merge must escalate even when a hold or a wait came between")
                self.assertEqual((esc["to"], esc["role"], esc["returns"]), ("Jarvis", "Head", 2))

    def test_a_refused_merge_then_a_cycle_keeps_loop_5_and_counts_at_the_return(self):
        for name, cycle in CYCLES.items():
            with self.subTest(cycle=name):
                t = XT(6)
                t.do("Head", {"kind": "MERGE_REFUSED"})
                before = counters(t)
                self.assertEqual(before[0], 5)
                self.assertEqual(t.s["loops"]["5"]["attempts"], {"_": 1})
                cycle(t)
                self.assertEqual(counters(t), before)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})            # the refused merge counts with the return (Q8)
                self.assertEqual(t.s["flags"].get("back_to_4_from_5"), 2)
                self.assertIsNotNone(t.s["flags"].get("escalated"))

    def test_a_cycle_after_the_escalation_keeps_both(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        esc = json.dumps(t.s["flags"].get("escalated"), sort_keys=True)
        before = counters(t)
        self.assertEqual(before[1], 2)
        CYCLES["hold and wait"](t)
        self.assertEqual(counters(t), before)
        self.assertEqual(json.dumps(t.s["flags"].get("escalated"), sort_keys=True), esc)


class AWaitingRowMovingUpKeepsItsWait(unittest.TestCase):
    """H3: an upward stage move keeps waiting_on (the same record) and the work_state; a wait never freezes the row."""

    def test_two_three_four_five(self):
        t = XT(2)
        wait(t)
        w0 = dict(t.s["waiting_on"])
        self.assertEqual((t.stage, t.s["work_state"]), (2, "waiting_on"))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual(t.stage, 3, "a wait does not freeze the row")
        self.assertEqual(t.s["waiting_on"], w0)
        self.assertEqual(t.s["work_state"], "waiting_on")
        t.green(H1)
        self.assertEqual(t.stage, 4)
        self.assertEqual(t.s["waiting_on"], w0)
        self.assertEqual(t.s["work_state"], "waiting_on")
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
        self.assertEqual(t.stage, 5)
        self.assertEqual(t.s["waiting_on"], w0)
        self.assertEqual(t.s["work_state"], "waiting_on")

    def test_set_at_three_kept_at_four(self):
        t = XT(3)
        wait(t)
        w0 = dict(t.s["waiting_on"])
        t.green(H1)
        self.assertEqual(t.stage, 4)
        self.assertEqual(t.s["waiting_on"], w0)
        self.assertEqual(t.s["work_state"], "waiting_on")
        unwait(t)                                                                  # control: clearing it after the move still works
        self.assertIsNone(t.s["waiting_on"])
        self.assertNotEqual(t.s["work_state"], "waiting_on")


EXPECTED_EVIDENCE = {                                                              # FIXED. PROVISIONAL, ALAN (N1 open): the set built at 6b2bbf9
    "PR_OPENED", "NEW_COMMIT", "MAP_DRAFTED", "CI_SCAN_GREEN", "CHECK_GREEN", "CHECK_RED", "CHECK_SKIPPED",
    "READ_APPROVE", "READ_CHANGES", "MERGED", "DONE_CHECK", "ACTIVITY",
}


class EvidenceEventsArePinned(unittest.TestCase):
    """PROVISIONAL, ALAN (N1 open). The list is read from core.mjs and compared with a FIXED set written here."""

    def test_the_set(self):
        js = "import { EVIDENCE_EVENTS } from './core.mjs'; console.log(JSON.stringify([...EVIDENCE_EVENTS].sort()));"
        r = subprocess.run(["node", "--input-type=module", "-e", js], cwd=XDIR, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(set(json.loads(r.stdout)), EXPECTED_EVIDENCE)


if __name__ == "__main__":
    unittest.main()
