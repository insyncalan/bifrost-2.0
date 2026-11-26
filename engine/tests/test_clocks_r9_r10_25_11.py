"""25-11 12:47, ALAN (M20968 on lang-alan-questions-25-11-v2.md; FINAL), two of his answers.
R9c 'yes' (it touches his FINAL 32, the verdict of 2cd7a68): evidence dated past the sweep still keeps the build at that sweep (BUILD_STAYS), but is from then on counted at the SWEEP's time: the next pair of logs is owed 2 h and 5 h of
building after it, the next decision 6 h after it. Before: a date 1000 h ahead left the row undecided for 41 days.
R10a '10 h only if D4 is changed': D4 is not changed, so the super alert of Merged is at 12 h (4 / 8 / 12, BUILDER.json), not at 10 h (Wanda 24-11 20:35).
READINGS (the safe side): 'the sweep' is the one that keeps the row, the BUILD_STAYS; what has been counted there is not counted again when its date comes. Evidence dated ahead that is recorded AFTER a BUILD_STAYS is no start of the pair
until its date comes (else the same 41 days), and keeps the row at the next decision. Only the 3.12 rule counts it so: the quiet clock, the chase and the 'ahead' list stay as M19839 (item 5) has them. Evidence that
is told again after the sweep is new evidence, also with the same date. R10a changes the one number: Merged is still checked once at 4 h (D4's words 'every 4 h' were not asked)."""
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_evidence_ahead_25_11 import L, LOG, PUSH  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
SEC = 1 / H
HOURS = [2, 5, 6]
DECIDED = ("BUILD_STAYS", "STAGE_RETURN")
MOVED = dict(LOG, commits_since_last=1)
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}
WAIT = {"kind": "SET_WAITING_ON", "target": "#1", "since": 1, "set_by": "Head"}


class B(L):
    """A build: ("log" | "moved" | "push", h) in the order they are recorded, h the date."""

    def __init__(self, *steps):
        super().__init__(2)
        self.add(*steps)

    def add(self, *steps):
        for what, h in steps:
            by, ev = {"log": ("CI", LOG), "moved": ("CI", MOVED), "push": ("FDE", PUSH)}[what]
            assert self.send(by, dict(ev), self.sec(h)) == "accepted", (what, h)
        return self

    def sec(self, h):
        return self.e + round(h * H)

    def sweep(self, h):
        scheduler.run_once(self.con, self.sec(h), XE)
        return self.kinds(*DECIDED)

    def hour(self, h):
        """One sweep as it runs: the decision, then the logs that are due (nothing in them)."""
        scheduler.run_once(self.con, self.sec(h), XE)
        scheduler.collect_logs(self.con, self.sec(h), lambda _: {k: v for k, v in LOG.items() if k != "kind"}, XE)

    def owed(self, h):
        return scheduler.log_due(self.s, self.sec(h), HOURS)

    def verdict(self, h):
        return scheduler.stop_verdict(self.s, self.sec(h), HOURS)[0]

    def when(self, *kinds):
        return [(json.loads(e)["kind"], (ts - self.e) / H) for e, ts in self.con.execute("SELECT event, ts FROM events ORDER BY seq") if json.loads(e)["kind"] in kinds]


AHEAD = (("log", 2), ("log", 5), ("push", 1000))


class CountedAtTheSweep(unittest.TestCase):
    def test_it_keeps_the_row_and_the_next_pair_and_decision_come_from_the_sweep(self):
        for h in (6 + SEC, 6.5, 7, 9, 12, 17.9, 1000):
            t = B(("log", 2), ("log", 5), ("push", h))
            self.assertEqual(t.sweep(6), ["BUILD_STAYS"], h)
            self.assertEqual([t.owed(x) for x in (6, 8 - SEC, 8, 9)], [False, False, True, True], h)
            t.add(("log", 8))
            self.assertEqual([t.owed(x) for x in (11 - SEC, 11)], [False, True], h)
            t.add(("log", 11))
            self.assertEqual((t.verdict(12 - SEC), t.sweep(12 - SEC)), ("early", ["BUILD_STAYS"]), h)
            self.assertEqual(t.at("Scheduler", {"kind": "STAGE_RETURN", "reason": "r", "since": t.s["stage_since"], "stage": 2}, 12 - SEC), "rejected", h)
            self.assertEqual(t.sweep(12), ["BUILD_STAYS", "STAGE_RETURN"], h)
            self.assertTrue(t.rebuilt_equal(), h)

    def test_the_sweeps_as_they_run_hour_by_hour(self):
        t = B()
        for h in range(1, 30):
            if h == 4:
                t.add(("push", 1000))
            t.hour(h)
            if h == 9:
                self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.when("BUILD_LOG", *DECIDED), [("BUILD_LOG", 2), ("BUILD_LOG", 5), ("BUILD_STAYS", 6), ("BUILD_LOG", 8), ("BUILD_LOG", 11), ("STAGE_RETURN", 12)])
        self.assertTrue(t.rebuilt_equal())

    def test_at_a_sweep_that_comes_late_it_is_the_time_of_that_sweep(self):
        t = B(*AHEAD)
        self.assertEqual(t.sweep(9.25), ["BUILD_STAYS"])
        self.assertEqual([t.owed(x) for x in (11.25 - SEC, 11.25)], [False, True])

    def test_it_does_not_count_again_when_its_date_comes(self):
        t = B(("log", 2), ("log", 5), ("push", 10))
        t.sweep(6)
        t.add(("log", 8), ("log", 11))
        self.assertEqual(t.sweep(12), ["BUILD_STAYS", "STAGE_RETURN"])

    def test_evidence_of_the_sweeps_second_or_before_it_counts_at_its_own_time(self):
        for h in (2, 5.5, 6):
            t = B(("log", 2), ("log", 5), ("push", h))
            self.assertEqual(t.sweep(6), ["BUILD_STAYS"], h)
            self.assertIsNone(t.s.get("build_evidence"), h)
            self.assertEqual([t.owed(x) for x in (max(h + 2 - SEC, 6), max(h + 2, 6))], [h == 2, True], h)

    def test_a_real_push_after_the_sweep_starts_the_pair_from_the_push(self):
        t = B(*AHEAD)
        t.sweep(6)
        t.add(("push", 7))
        self.assertEqual([t.owed(x) for x in (8.5, 9 - SEC, 9)], [False, False, True])
        t.add(("log", 9), ("log", 12))
        self.assertEqual((t.verdict(13 - SEC), t.sweep(13)), ("early", ["BUILD_STAYS", "STAGE_RETURN"]))
        self.assertTrue(t.rebuilt_equal())

    def test_a_late_line_after_the_sweep_moves_nothing_back(self):
        t = B(*AHEAD)
        t.sweep(6)
        t.add(("push", 4))
        self.assertEqual([t.owed(x) for x in (8 - SEC, 8)], [False, True])

    def test_told_again_after_the_sweep_it_is_new_evidence_whatever_its_date(self):
        for again in (900, 1000, 1100):
            t = B(*AHEAD)
            t.sweep(6)
            t.add(("push", again))
            self.assertEqual([t.owed(x) for x in (8 - SEC, 8)], [False, True], again)
            t.add(("log", 8), ("log", 11))
            self.assertEqual(t.sweep(12), ["BUILD_STAYS"] * 2, again)
            self.assertEqual([t.owed(x) for x in (14 - SEC, 14)], [False, True], again)
            t.add(("log", 14), ("log", 17))
            self.assertEqual((t.verdict(18 - SEC), t.sweep(18)), ("early", ["BUILD_STAYS"] * 2 + ["STAGE_RETURN"]), again)
            self.assertTrue(t.rebuilt_equal(), again)

    def test_told_between_the_new_logs_it_keeps_the_row(self):
        t = B(*AHEAD)
        t.sweep(6)
        t.add(("log", 8), ("push", 9), ("log", 11))
        self.assertEqual(t.sweep(12), ["BUILD_STAYS"] * 2)

    def test_a_row_that_stayed_for_another_reason_first(self):
        t = B(("moved", 2), ("log", 5))
        self.assertEqual(t.sweep(6), ["BUILD_STAYS"])
        t.add(("push", 6.1), ("push", 1000))
        self.assertEqual([t.owed(x) for x in (8.1 - SEC, 8.1)], [False, True])                # not 41 days: the pair starts at the last evidence that has come
        t.add(("log", 8.1), ("log", 11.1))
        self.assertEqual(t.sweep(12.1), ["BUILD_STAYS"] * 2)
        self.assertEqual([t.owed(x) for x in (14.1 - SEC, 14.1)], [False, True])

    def test_when_the_date_of_one_told_after_the_sweep_comes_it_starts_the_pair(self):
        t = B(("moved", 2), ("log", 5))
        t.sweep(6)
        t.add(("push", 6), ("push", 7))
        self.assertEqual([t.owed(x) for x in (6.5, 7, 8, 9 - SEC, 9)], [False, False, False, False, True])

    def test_with_nothing_dated_ahead_it_is_as_it_was(self):
        self.assertEqual(B(("log", 2), ("push", 2), ("log", 5)).sweep(6), ["BUILD_STAYS"])     # of the first log's second
        t = B(("moved", 2), ("log", 5))                                                          # movement in a log, no evidence at all
        t.sweep(6)
        self.assertTrue(t.owed(6.5))
        t = B(("moved", 2), ("log", 5), ("push", 5.5))                                           # one line told twice, a hold in between: the hours of the second time
        t.sweep(6)
        t.at("Head", dict(HOLD), 6.5)
        t.at("Head", {"kind": "CLEAR_HOLD", "reason": "r"}, 8.5)
        t.add(("push", 5.5))
        self.assertEqual(t.s["evidence_at"], 3.5 * H)
        self.assertTrue(t.owed(8.5))
        t.add(("log", 8.6), ("log", 11.6))
        self.assertEqual((t.verdict(11.7), t.sweep(11.7)), ("stop", ["BUILD_STAYS", "STAGE_RETURN"]))

    def test_a_hold_after_the_sweep_moves_both_by_its_hours(self):
        t = B(*AHEAD)
        t.sweep(6)
        t.at("Head", dict(HOLD), 7)
        t.at("Head", {"kind": "CLEAR_HOLD", "reason": "r"}, 10)
        self.assertEqual([t.owed(x) for x in (11 - SEC, 11)], [False, True])
        t.add(("log", 11), ("log", 14))
        self.assertEqual((t.verdict(15 - SEC), t.sweep(15)), ("early", ["BUILD_STAYS", "STAGE_RETURN"]))

    def test_a_hold_before_the_sweep_is_off_its_time(self):
        t = B(("log", 2))
        t.at("Head", dict(HOLD), 3)
        t.at("Head", {"kind": "CLEAR_HOLD", "reason": "r"}, 7)
        t.add(("log", 9), ("push", 1000))
        self.assertEqual(t.sweep(10), ["BUILD_STAYS"])
        self.assertEqual(t.s["build_evidence"], [[t.sec(10), 6 * H]])
        self.assertEqual([t.owed(x) for x in (12 - SEC, 12)], [False, True])

    def test_the_clear_of_a_wait_after_it_gives_its_own_start(self):
        t = B(*AHEAD)
        t.sweep(6)
        t.at("Head", dict(WAIT), 7)
        t.at("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"}, 9)
        self.assertEqual([t.owed(x) for x in (11 - SEC, 11)], [False, True])

    def test_the_quiet_clock_the_chase_and_the_list_stay_as_they_were(self):
        t = B(*AHEAD)
        t.sweep(6)
        self.assertEqual((t.s["evidence_ts"], t.s["evidence_times"], t.s["evidence_at"]), (t.sec(1000), [[t.sec(1000), 1000 * H]], 1000 * H))
        self.assertEqual(scheduler.quiet_for(t.s, t.sec(7)), 7 * H)
        self.assertEqual(scheduler.run_once(t.con, t.sec(7), XE)["ahead"], ["T"])

    def test_a_new_visit_starts_without_it(self):
        t = B(*AHEAD)
        t.sweep(6)
        self.assertEqual(t.s["build_evidence"], [[t.sec(6), 6 * H]])
        t.at("Head", {"kind": "BUILDER_RELEASED"}, 6.5)
        self.assertIsNone(t.s["build_evidence"])
        t.at("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"}, 6.6)
        t.e = t.s["stage_since"]
        t.add(("log", 2), ("log", 5))
        self.assertEqual(t.sweep(6), ["BUILD_STAYS", "STAGE_RETURN"])

    def test_the_list_does_not_grow_for_ever(self):
        t = XT(2)
        e, ok = t.s["stage_since"], lambda by, ev, h: XE.decide(t._st, by, ev, e + round(h * H))
        for by, ev, h in (("CI", LOG, 2), ("CI", LOG, 5), ("FDE", PUSH, 1000), ("Scheduler", {"kind": "BUILD_STAYS", "why": "x"}, 6)):
            t._st = ok(by, dict(ev), h)
        for n in range(205):
            t._st = ok("FDE", dict(PUSH), 7 + n * SEC)
        self.assertEqual((len(t.s["build_evidence"]), t.s["build_evidence"][-1]), (200, [e + 7 * H + 204, 7 * H + 204]))
        t._st = ok("FDE", dict(PUSH), 7 + 204 * SEC)                                             # one second is in it once
        self.assertEqual([x[0] for x in t.s["build_evidence"]].count(e + 7 * H + 204), 1)

    def test_a_row_stored_by_the_code_before_is_decided_after_one_more_pair(self):
        t = B(*AHEAD)
        t.sweep(6)
        st = ledger.load_state(t.con, "T")
        st["context"].pop("build_evidence")
        t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        self.assertTrue(t.owed(8))
        t.add(("log", 8), ("log", 11))
        self.assertEqual(t.sweep(12), ["BUILD_STAYS"] * 2)
        self.assertEqual([t.owed(x) for x in (14 - SEC, 14)], [False, True])
        t.add(("log", 14), ("log", 17))
        self.assertEqual(t.sweep(18), ["BUILD_STAYS"] * 2 + ["STAGE_RETURN"])
        t = B(("moved", 2), ("log", 5), ("push", 5))                                             # older still: without the hours of its evidence
        t.sweep(6)
        st = ledger.load_state(t.con, "T")
        for k in ("evidence_at", "evidence_times"):
            st["context"].pop(k)
        t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        self.assertTrue(t.owed(7))
        t.add(("log", 8), ("log", 11))
        self.assertEqual(t.sweep(11), ["BUILD_STAYS", "STAGE_RETURN"])


class TheTwoHalves(unittest.TestCase):
    def test_the_machine_and_the_sweep_decide_alike(self):
        """The sweep's verdict and what the machine takes, on random builds with dates behind, at and ahead of the sweep: each decision is accepted exactly when the sweep's verdict is that one."""
        seen = {}
        for seed in range(40):
            r = random.Random(seed)
            t = XT(2)
            e, h = t.s["stage_since"], 0.0
            for _ in range(16):
                h += r.choice([0.5, 1, 1, 2, 3])
                kind = r.choice(["log"] * 5 + ["moved", "push", "ahead", "ahead", "late", "hold", "unhold", "wait", "unwait"])
                by, ev = {"log": ("CI", LOG), "moved": ("CI", MOVED), "hold": ("Head", HOLD), "unhold": ("Head", {"kind": "CLEAR_HOLD", "reason": "r"}), "wait": ("Head", WAIT),
                          "unwait": ("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})}.get(kind, ("FDE", PUSH))
                t.ts = e + round((h + {"ahead": r.choice([SEC, 1, 4, 1000]), "late": -r.choice([SEC, 1, 5])}.get(kind, 0)) * H) - 60
                t.refused(by, dict(ev))
                now = e + round(h * H) + r.choice([0, 1])
                verdict = scheduler.stop_verdict(t.s, now, HOURS)[0]
                seen[verdict] = seen.get(verdict, 0) + 1
                for want, d in (("stop", {"kind": "STAGE_RETURN", "reason": "r"}), ("stays", {"kind": "BUILD_STAYS", "why": "x"}), ("not checked", {"kind": "BUILD_NOT_CHECKED", "why": "x"})):
                    try:
                        after = XE.decide(t._st, "Scheduler", d, now)
                    except scheduler.Rejected:
                        after = None
                    self.assertEqual(after is not None, verdict == want, (seed, h, verdict, want))
                    if after is not None and want != "not checked":
                        t._st = after
                        break
                if t.stage != 2:
                    break
        for v in ("stop", "stays", "not checked", "early", "exempt"):
            self.assertGreater(seen.get(v, 0), 3, seen)


class Merged(unittest.TestCase):
    def test_r10a_4_8_12_not_10(self):
        self.assertEqual(scheduler.file_stage_hours()[6], [4, 8, 12])
        t = XT(7)
        self.assertEqual(t.stage, 6)
        e = t.s["stage_since"]
        C = ("STUCK_CHECK", None)                                       # moved with 3.5 (Wanda 26-11 09:53): was ... (8, [("STUCK_ALERT", "alert")]) ... (12, [("STUCK_ALERT", "super")]), (40, []) (one check, at 4 h)
        for h, want in ((4 - SEC, []), (4, [C]), (8 - SEC, []), (8, [("STUCK_ALERT", "alert"), C]), (10, []), (11, []), (12 - SEC, []), (12, [("STUCK_ALERT", "super"), C]), (16 - SEC, []), (16, [C]), (40, [C]), (41, [])):
            got = scheduler.due("T", t.s, e + round(h * H))
            self.assertEqual([(x["event"]["kind"], x["event"].get("level")) for x in got], want, h)
            for x in got:
                t._st = XE.decide(t._st, "Scheduler", x["event"], e + round(h * H))

    def test_the_file_says_whose_hours_they_are(self):
        note = json.loads((Path(__file__).resolve().parent.parent / "rulesets" / "BUILDER.json").read_text())["stage_hours_note"]
        self.assertIn("4 / 8 / 12 (Alan", note)
        self.assertNotIn("4 / 8 / 10", note)


if __name__ == "__main__":
    unittest.main()
