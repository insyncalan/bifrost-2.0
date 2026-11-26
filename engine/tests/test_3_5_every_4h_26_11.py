"""Ruling 3.5 (Wanda 26-11 09:53, WO-M23056, PROVISIONAL), from the box words 'check every 4 h': one check at each 4 h of continuous stage age (4, 8, 12 ...) while the
row stays there; alert at 8 h and super alert once each per stage entry. Same reading for the 'check every 4 h' in 3.4 (stages 4 and 5).
Stage age is continuous: time on hold does not count (endHold, as every other clock); a stage move starts the count again. The checks are one per 4 h step, not one per sweep.
HOURS: the super alert at Merged stays 12 h (BUILDER.json stage_hours "6": [4, 8, 12], Alan R10a 25-11 12:47); the ruling's '10 h at Merged' is listed as a conflict, not built.
READING (mine, pinned below): a sweep that comes after more than one step has passed says one check, for the step it is in (a missed step is not said late)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

H = 3600
HOLD = {"kind": "SET_HOLD", "why": "waits for the Human", "release_condition": "their word"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "said"}
STAGES = ((4, 4), (5, 5), (7, 6))                                       # helper step -> stage: 7 is Merged (stage 6)


class Row:
    """One ticket in a real store; sweeps and facts at hours after its stage entry (wall clock)."""

    def __init__(self, step):
        self.con = db.migrate(db.connect())
        t = XT(step)
        for i, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(self.con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"o{i}", "ts": ts}, XE)["status"] == "accepted"
        self.since = self.ctx()["stage_since"]
        self.n = 0

    def ctx(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T1'").fetchone()[0])["context"]

    def at(self, h):
        return self.since + int(round(h * H))

    def sweep(self, *hours):
        for h in hours:
            scheduler.run_once(self.con, self.at(h), XE)

    def do(self, h, by, ev):
        self.n += 1
        got = ledger.submit(self.con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"f{self.n}", "ts": self.at(h)}, XE)
        assert got["status"] == "accepted", got
        return got

    def events(self, kind=None):
        rows = [(json.loads(r[0]), r[1]) for r in self.con.execute("SELECT event, ts FROM events WHERE signed_by='Scheduler' ORDER BY seq")]
        return [(e, ts) for e, ts in rows if kind is None or e["kind"] == kind]

    def checks(self):
        return [round((ts - self.since) / H, 2) for _, ts in self.events("STUCK_CHECK")]

    def levels(self):
        return [e.get("level") for e, _ in self.events("STUCK_ALERT")]


class EveryFourHours(unittest.TestCase):
    def test_merged_checks_at_each_4h_of_its_stay(self):
        for step, stage in STAGES:
            r = Row(step)
            self.assertEqual(r.ctx()["stage"], stage)
            r.sweep(*[h / 2 for h in range(0, 61)])                     # a sweep every half hour, 0 to 30 h
            self.assertEqual(r.checks(), [4, 8, 12, 16, 20, 24, 28], stage)
            self.assertEqual(r.levels(), ["alert", "super"], stage)

    def test_a_sweep_at_each_step_says_one_check_each(self):
        for step, stage in STAGES:
            r = Row(step)
            r.sweep(4, 8, 12, 30)
            self.assertEqual(len(r.checks()), 4, (stage, r.checks()))   # 4, 8, 12 and the 28-32 step at 30
            r.sweep(30, 31, 31.9)
            self.assertEqual(len(r.checks()), 4, "one per 4 h step, not per sweep")
            r.sweep(32)
            self.assertEqual(len(r.checks()), 5)

    def test_the_steps_are_of_the_stay_not_of_the_last_check(self):
        for step, stage in STAGES:
            r = Row(step)
            r.sweep(5, 8.5)                                             # the second step began at 8 h: 3.5 h after the first check, still checked
            self.assertEqual(r.checks(), [5, 8.5], stage)
            r.sweep(11.9, 12)
            self.assertEqual(r.checks(), [5, 8.5, 12], stage)

    def test_each_boundary_at_the_second(self):
        for step, stage in STAGES:
            r = Row(step)
            for h in (4, 8, 12):
                scheduler.run_once(r.con, r.at(h) - 1, XE)
                n = len(r.checks())
                scheduler.run_once(r.con, r.at(h), XE)
                self.assertEqual(len(r.checks()), n + 1, (stage, h))

    def test_reading_a_late_sweep_says_one_check_for_the_step_it_is_in(self):
        for step, stage in STAGES:
            r = Row(step)
            r.sweep(4.5, 12.25)                                         # steps 2 (8 h) and 3 (12 h) both passed between the sweeps
            self.assertEqual(r.checks(), [4.5, 12.25], stage)
            self.assertEqual(r.events("STUCK_CHECK")[-1][0]["hours"], 12, "the hours told are the stay's")
            r.sweep(15.9, 16)
            self.assertEqual(r.checks(), [4.5, 12.25, 16], stage)

    def test_the_alert_and_the_super_alert_once_each_per_stage_entry(self):
        for step, stage in STAGES:
            r = Row(step)
            r.sweep(*range(0, 49))
            self.assertEqual(r.levels(), ["alert", "super"], stage)
            alerts = [(round((ts - r.since) / H), e.get("level")) for e, ts in r.events("STUCK_ALERT")]
            self.assertEqual(alerts, [(8, "alert"), (12, "super")], stage)

    def test_merged_super_alert_stays_12h_by_the_file(self):
        self.assertEqual(scheduler.file_stage_hours()[6], [4, 8, 12])   # Alan R10a 25-11 12:47; the ruling's 10 h is a conflict listed, not built
        r = Row(7)
        r.sweep(10, 11.9)
        self.assertEqual(r.levels(), ["alert"])
        r.sweep(12)
        self.assertEqual(r.levels(), ["alert", "super"])


class Hold(unittest.TestCase):
    def test_a_hold_pauses_the_stage_age(self):
        for step, stage in STAGES:
            r = Row(step)
            r.sweep(4)
            r.do(5, "Head", HOLD)
            r.sweep(6, 8)                                               # held: no clock runs
            r.do(8, "Head", CLEAR)                                      # 3 h on hold: the stage age is 5 h at 8 h
            r.sweep(10.9)
            self.assertEqual(r.checks(), [4], stage)
            r.sweep(11)                                                 # age 8 h
            self.assertEqual(r.checks(), [4, 11], stage)
            self.assertEqual(r.levels(), ["alert"], stage)
            r.sweep(14.9, 15)                                           # age 12 h at 15
            self.assertEqual(r.checks(), [4, 11, 15], stage)
            self.assertEqual(r.levels(), ["alert", "super"], stage)

    def test_a_hold_before_the_first_check(self):
        for step, stage in STAGES:
            r = Row(step)
            r.do(1, "Head", HOLD)
            r.do(3, "Head", CLEAR)
            r.sweep(4, 5.9)
            self.assertEqual(r.checks(), [], stage)
            r.sweep(6, 10)
            self.assertEqual(r.checks(), [6, 10], stage)

    def test_two_holds_in_one_stay(self):
        r = Row(4)
        r.do(1, "Head", HOLD)
        r.do(2, "Head", CLEAR)
        r.sweep(5)
        r.do(6, "Head", HOLD)
        r.do(8, "Head", CLEAR)                                          # 3 h held in all: age 8 h at 11 h
        r.sweep(9, 10.9, 11)
        self.assertEqual(r.checks(), [5, 11])


class StageMove(unittest.TestCase):
    def test_a_stage_move_starts_the_count_again(self):
        r = Row(4)
        r.sweep(4, 8, 9)
        self.assertEqual((r.checks(), r.levels()), ([4, 8], ["alert"]))
        r.do(9, "FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
        self.assertEqual(r.ctx()["stage"], 5)
        new = r.ctx()["stage_since"]
        self.assertEqual(new, r.at(9))
        r.sweep(12.9)                                                   # 3.9 h in stage 5
        self.assertEqual(r.checks(), [4, 8])
        r.sweep(13, 17)
        self.assertEqual(r.checks(), [4, 8, 13, 17])
        self.assertEqual(r.levels(), ["alert", "alert"], "the alert is once per stage entry: stage 5 has its own")
        self.assertEqual([e["stage"] for e, _ in r.events("STUCK_CHECK")], [4, 4, 5, 5])


class Due(unittest.TestCase):
    def test_due_is_pure_and_a_check_once_said_is_not_said_again(self):
        r = Row(7)
        r.sweep(4)
        st = r.ctx()
        self.assertEqual([e["event"]["kind"] for e in scheduler.due("T1", st, r.at(7.9))], [])
        got = [e for e in scheduler.due("T1", st, r.at(8)) if e["event"]["kind"] == "STUCK_CHECK"]
        self.assertEqual(len(got), 1)
        self.assertEqual(got, [e for e in scheduler.due("T1", st, r.at(8)) if e["event"]["kind"] == "STUCK_CHECK"], "the same now makes the same order")

    def test_due_after_a_hold_owes_no_check_before_the_next_step(self):
        for step, stage in STAGES:
            r = Row(step)
            r.sweep(4)
            r.do(5, "Head", HOLD)
            r.do(8, "Head", CLEAR)
            st = r.ctx()
            self.assertEqual([e for e in scheduler.due("T1", st, r.at(10.9)) if e["event"]["kind"] == "STUCK_CHECK"], [], "due itself owes nothing: not left to the order_ref")
            self.assertEqual(len([e for e in scheduler.due("T1", st, r.at(11)) if e["event"]["kind"] == "STUCK_CHECK"]), 1, stage)

    def test_the_order_ref_names_the_step(self):
        r = Row(7)
        r.sweep(4, 8)
        refs = [x[0] for x in r.con.execute("SELECT order_ref FROM events WHERE signed_by='Scheduler' AND json_extract(event,'$.kind')='STUCK_CHECK' ORDER BY seq")]
        self.assertEqual(len(set(refs)), 2)
        self.assertTrue(all(ref.startswith(f"SCHED-T1-STUCK_CHECK-s6-{r.since}-") for ref in refs), refs)


class OldLogs(unittest.TestCase):
    def test_an_old_log_with_the_single_merged_check_folds_and_goes_on_at_the_next_step(self):
        r = Row(7)
        old = {"kind": "STUCK_CHECK", "scheduler": 1, "since": r.since, "stage": 6, "hours": 4, "step": 0}      # as the build before 3.5 wrote it
        ledger.submit(r.con, {"ticket": "T1", "event": old, "signed_by": "Scheduler", "order_ref": f"SCHED-T1-STUCK_CHECK-s6-{r.since}-step0", "ts": r.at(4.5)}, XE)
        before, after = ledger.rebuild(r.con, XE)
        self.assertEqual(before, after, "rebuild equal")
        r.sweep(7.9)
        self.assertEqual(r.checks(), [4.5])
        r.sweep(8)
        self.assertEqual(r.checks(), [4.5, 8])

    def test_an_old_log_of_stage_4_checks_folds(self):
        r = Row(4)
        for i, h in enumerate((4, 9)):                                  # the build before 3.5: every 4 h from the last check, keyed by wall hours
            ev = {"kind": "STUCK_CHECK", "scheduler": 1, "since": r.since, "stage": 4, "hours": int(h)}
            ledger.submit(r.con, {"ticket": "T1", "event": ev, "signed_by": "Scheduler", "order_ref": f"SCHED-T1-STUCK_CHECK-s4-{r.since}-{i + 1}", "ts": r.at(h)}, XE)
        before, after = ledger.rebuild(r.con, XE)
        self.assertEqual(before, after, "rebuild equal")
        r.sweep(11.9)
        self.assertEqual(r.checks(), [4, 9])
        r.sweep(12)
        self.assertEqual(r.checks(), [4, 9, 12])


if __name__ == "__main__":
    unittest.main()
