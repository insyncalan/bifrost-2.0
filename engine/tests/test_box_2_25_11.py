"""Box 2 (25-11): bifrost/scheduler.py alerts, pinned from several sides so a one-place change of a boundary, a timer name, a branch or a parameter turns a test red:
due() (stage 0 unassigned, stages 3-6 stuck check / alert / super, stage 1 balance, stage 2 deep dive, the ruled-hours path, the stop and `again`, the cut alert
and the stalled call), balance(), cut_alert() and the report line of each alert kind. Pure states in, no clock, no database; `hours={}` and `stall={}` switch
the ruled hours and the stall file off where the old `timers` are under test, and the timers handed in differ from the file's so a wrong name is seen."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import scheduler  # noqa: E402

H = 3600
S = 1_700_000_000
CUSTOM = {"stage0_assign_after_h": 5, "check_every_h": 3, "alert_after_h": 7, "super_alert_after_h": 11, "balance_every_h": 6,
          "deep_dive_every_h": 9, "release_builder_after_idle_h": 2, "cut_alert_after_h": 13, "stage1_escalate_after_h": 10 ** 6}      # (R4's clock, ALAN 25-11 12:47, is off here: test_stage1_r4_25_11; a build without R4 does not read it)


def mk(stage, flags=None, **top):
    s = {"exists": True, "closed": None, "held": None, "stage": stage, "stage_since": S, "flags": dict(flags or {})}
    s.update(top)
    return s


def due(state, h, timers=CUSTOM, hours={}, stall={}, **kw):      # noqa: B006
    return scheduler.due("T1", state, S + h if isinstance(h, int) else S + int(h * H), timers=timers, hours=hours, stall=stall, **kw)


def kl(envs):
    return [(e["event"]["kind"], e["event"].get("level")) for e in envs]


def kinds(envs):
    return [e["event"]["kind"] for e in envs]


class Guards(unittest.TestCase):
    def test_no_clock_for_a_missing_closed_held_or_unknown_ticket(self):
        self.assertEqual(scheduler.due("T1", None, S + 99 * H, timers=CUSTOM, hours={}, stall={}), [])
        self.assertEqual(scheduler.due("T1", {}, S + 99 * H, timers=CUSTOM, hours={}, stall={}), [])
        self.assertEqual(due(mk(0, exists=False), 99 * H), [])
        self.assertEqual(due(mk(3, closed={"kind": "x"}), 99 * H), [])
        self.assertEqual(due(mk(3, held={"by": "Head"}), 99 * H), [])
        self.assertNotEqual(due(mk(3), 99 * H), [])          # the same row without the mark is owed something


class Unassigned(unittest.TestCase):
    def test_stage_0_boundary_payload_and_order_ref(self):
        self.assertEqual(due(mk(0), 5 * H - 1), [])
        got = due(mk(0), 5 * H)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0], {"ticket": "T1", "event": {"kind": "UNASSIGNED_ALERT", "scheduler": 1, "since": S, "stage": 0, "hours": 5},
                                  "signed_by": "Scheduler", "ts": S + 5 * H, "order_ref": f"SCHED-T1-UNASSIGNED_ALERT-s0-{S}"})
        self.assertEqual(due(mk(0), 9 * H + 1800)[0]["event"]["hours"], 9)           # floor of the hours

    def test_stage_0_uses_the_stage0_timer_not_another_name(self):
        for other in ("check_every_h", "alert_after_h", "super_alert_after_h", "balance_every_h", "deep_dive_every_h", "cut_alert_after_h"):
            with self.subTest(other=other):
                self.assertEqual(due(mk(0), 3 * H), [])          # check 3 h is not the assign time
        self.assertEqual(due(mk(0), 7 * H - 1)[0]["event"]["hours"], 6)
        self.assertEqual(kinds(due(mk(0), 5 * H, timers=dict(CUSTOM, stage0_assign_after_h=2))), ["UNASSIGNED_ALERT"])
        self.assertEqual(due(mk(0), 5 * H, timers=dict(CUSTOM, stage0_assign_after_h=6)), [])

    def test_stage_0_default_timers_come_from_the_gate_file_4_hours(self):
        self.assertEqual(scheduler.due("T1", mk(0), S + 4 * H - 1, hours={}, stall={}), [])
        self.assertEqual(kinds(scheduler.due("T1", mk(0), S + 4 * H, hours={}, stall={})), ["UNASSIGNED_ALERT"])

    def test_stage_0_once_per_entry_exactly_at_the_stage_since(self):
        self.assertEqual(kinds(due(mk(0, {"assign_fde_ts": S - 1}), 5 * H)), ["UNASSIGNED_ALERT"])
        self.assertEqual(due(mk(0, {"assign_fde_ts": S}), 5 * H), [])
        self.assertEqual(due(mk(0, {"assign_fde_ts": S + 1}), 5 * H), [])
        self.assertEqual(kinds(due(mk(0, {"assign_fde_ts": 0}), 5 * H)), ["UNASSIGNED_ALERT"])

    def test_stage_0_a_wait_is_exempt_a_hold_time_is_off_the_clock(self):
        self.assertEqual(due(mk(0, work_state="waiting_on", waiting_on={"target": "x"}), 50 * H), [])
        self.assertEqual(due(mk(0, work_state="active"), 5 * H)[0]["event"]["kind"], "UNASSIGNED_ALERT")
        paused = mk(0, {"paused_in_stage": 2 * H})
        self.assertEqual(due(paused, 7 * H - 1), [])
        self.assertEqual(due(paused, 7 * H)[0]["event"]["hours"], 5)

    def test_stage_0_does_not_leak_into_other_stages(self):
        for stage in (1, 2, 7):
            with self.subTest(stage=stage):
                self.assertNotIn("UNASSIGNED_ALERT", kinds(due(mk(stage), 5 * H)))


class Stuck(unittest.TestCase):
    def test_alert_and_super_boundaries_in_each_stage_3_to_6(self):
        for stage in (3, 4, 5, 6):
            with self.subTest(stage=stage):
                self.assertEqual([k for k in kl(due(mk(stage), 7 * H - 1)) if k[0] == "STUCK_ALERT"], [])
                a = [e for e in due(mk(stage), 7 * H) if e["event"]["kind"] == "STUCK_ALERT"]
                self.assertEqual(len(a), 1)
                self.assertEqual(a[0]["event"], {"kind": "STUCK_ALERT", "scheduler": 1, "since": S, "stage": stage, "level": "alert", "hours": 7})
                self.assertEqual(a[0]["order_ref"], f"SCHED-T1-STUCK_ALERT-s{stage}-{S}-alert")
                self.assertEqual(a[0]["ts"], S + 7 * H)
                self.assertEqual(a[0]["signed_by"], "Scheduler")
                self.assertEqual([k for k in kl(due(mk(stage), 11 * H - 1)) if k[0] == "STUCK_ALERT"], [("STUCK_ALERT", "alert")])
                s = [e for e in due(mk(stage), 11 * H) if e["event"]["kind"] == "STUCK_ALERT"]
                self.assertEqual(len(s), 1)
                self.assertEqual((s[0]["event"]["level"], s[0]["event"]["hours"], s[0]["event"]["stage"]), ("super", 11, stage))
                self.assertEqual(s[0]["order_ref"], f"SCHED-T1-STUCK_ALERT-s{stage}-{S}-super")

    def test_stage_2_and_7_have_no_stuck_alert_under_the_old_timers(self):
        for stage in (2, 7):
            with self.subTest(stage=stage):
                self.assertEqual([e for e in due(mk(stage), 40 * H) if e["event"]["kind"] in ("STUCK_ALERT", "STUCK_CHECK")], [])
        for stage in (0, 1):
            with self.subTest(stage=stage):
                self.assertEqual([e for e in due(mk(stage), 40 * H) if e["event"]["kind"] in ("STUCK_ALERT", "STUCK_CHECK")], [])

    def test_the_flag_decides_what_is_not_said_twice(self):
        self.assertEqual(kl(due(mk(4, {"stuck_level": "alert", "last_check_ts": S + 7 * H}), 7 * H)), [])
        self.assertEqual(kl(due(mk(4, {"stuck_level": "super", "last_check_ts": S + 11 * H}), 11 * H)), [])
        self.assertEqual(kl(due(mk(4, {"stuck_level": "super", "last_check_ts": S + 40 * H}), 40 * H)), [])
        self.assertEqual(kl(due(mk(4, {"stuck_level": "alert", "last_check_ts": S + 11 * H}), 11 * H)), [("STUCK_ALERT", "super")])
        self.assertEqual(kl(due(mk(4, {"stuck_level": None, "last_check_ts": S + 11 * H}), 11 * H)), [("STUCK_ALERT", "super")])      # one line: not alert and super both
        self.assertEqual(kl(due(mk(4, {"stuck_level": "other", "last_check_ts": S + 7 * H}), 7 * H)), [("STUCK_ALERT", "alert")])
        self.assertEqual(kl(due(mk(4, {"stuck_level": "super", "last_check_ts": S + 8 * H}), 8 * H)), [])      # a super is never followed by an alert

    def test_check_every_period_boundary_payload_key_and_order(self):
        self.assertEqual(kinds(due(mk(5), 3 * H - 1)), [])
        got = due(mk(5), 3 * H)
        self.assertEqual(got[0]["event"], {"kind": "STUCK_CHECK", "scheduler": 1, "since": S, "stage": 5, "hours": 3})
        self.assertEqual(got[0]["order_ref"], f"SCHED-T1-STUCK_CHECK-s5-{S}-1")
        self.assertEqual(due(mk(5), 6 * H)[0]["order_ref"], f"SCHED-T1-STUCK_CHECK-s5-{S}-2")
        self.assertEqual(due(mk(5, {"stuck_level": "super"}), 6 * H + 3 * H - 1)[0]["order_ref"], f"SCHED-T1-STUCK_CHECK-s5-{S}-2")
        self.assertEqual(due(mk(5, {"stuck_level": "super"}), 6 * H + 3 * H - 1)[0]["event"]["hours"], 8)
        self.assertEqual(kinds(due(mk(5), 7 * H)), ["STUCK_ALERT", "STUCK_CHECK"])      # the alert is listed before the check
        self.assertEqual(kinds(due(mk(5), 11 * H)), ["STUCK_ALERT", "STUCK_CHECK"])

    def test_check_since_the_last_check_and_the_pause_since_it(self):
        f = {"last_check_ts": S + 5 * H, "stuck_level": "alert"}
        self.assertEqual(kinds(due(mk(5, f), 6 * H - 1)), [])      # moved with 3.5 (Wanda 26-11 09:53): was due(mk(5, f), 8 * H - 1) -> [] (the steps are of the stay, 3 h here: 3, 6, 9; not 3 h after the check)
        self.assertEqual(kinds(due(mk(5, f), 6 * H)), ["STUCK_CHECK"])      # moved with 3.5 (Wanda 26-11 09:53): was due(mk(5, f), 8 * H) -> ["STUCK_CHECK"]
        self.assertEqual(kinds(due(mk(5, f), 8 * H)), ["STUCK_CHECK"])      # moved with 3.5 (Wanda 26-11 09:53): the 6 h step not yet said at 8 h
        old = {"last_check_ts": S - 100 * H, "stuck_level": "alert"}              # a check older than the entry counts from the entry
        self.assertEqual(kinds(due(mk(5, old), 3 * H - 1)), [])
        self.assertEqual(kinds(due(mk(5, old), 3 * H)), ["STUCK_CHECK"])
        p = {"stuck_level": "alert", "paused_since_check": 2 * H, "paused_in_stage": 2 * H}      # moved with 3.5 (Wanda 26-11 09:53), input adapted: was without paused_in_stage (endHold writes both)
        self.assertEqual(kinds(due(mk(5, p), 5 * H - 1)), [])
        self.assertEqual(kinds(due(mk(5, p), 5 * H)), ["STUCK_CHECK"])

    def test_the_hold_time_of_the_stage_is_off_the_alert_clock(self):
        s = mk(4, {"paused_in_stage": 2 * H, "last_check_ts": S + 100 * H})
        self.assertEqual(kl(due(s, 9 * H - 1)), [])
        self.assertEqual(kl(due(s, 9 * H)), [("STUCK_ALERT", "alert")])
        self.assertEqual(due(s, 9 * H)[0]["event"]["hours"], 7)
        self.assertEqual(kl(due(s, 13 * H)), [("STUCK_ALERT", "super")])

    def test_each_timer_is_read_by_its_own_name(self):
        for name, h, kind in (("alert_after_h", 4, "STUCK_ALERT"), ("super_alert_after_h", 9, "STUCK_ALERT"), ("check_every_h", 5, "STUCK_CHECK")):
            with self.subTest(name=name):
                t = dict(CUSTOM, **{name: h})
                self.assertEqual(due(mk(3, {"stuck_level": "super", "last_check_ts": S + 99 * H}), h * H - 1, timers=t), [])
        t = dict(CUSTOM, alert_after_h=2, check_every_h=100)
        self.assertEqual(kl(due(mk(3), 2 * H, timers=t)), [("STUCK_ALERT", "alert")])
        t = dict(CUSTOM, super_alert_after_h=8, check_every_h=100)
        self.assertEqual(kl(due(mk(3), 8 * H, timers=t)), [("STUCK_ALERT", "super")])
        t = dict(CUSTOM, check_every_h=1)
        self.assertEqual(kinds(due(mk(3), 1 * H, timers=t)), ["STUCK_CHECK"])

    def test_default_timers_are_the_gate_files_4_8_12(self):
        def d(stage, h, flags=None):
            return scheduler.due("T1", mk(stage, flags), S + h, hours={}, stall={})
        self.assertEqual(d(4, 4 * H - 1), [])
        self.assertEqual(kinds(d(4, 4 * H)), ["STUCK_CHECK"])
        self.assertEqual(kl(d(4, 8 * H - 1, {"last_check_ts": S + 8 * H - 1})), [])
        self.assertEqual(kl(d(4, 8 * H, {"last_check_ts": S + 8 * H})), [("STUCK_ALERT", "alert")])
        self.assertEqual(kl(d(4, 12 * H - 1, {"last_check_ts": S + 12 * H - 1})), [("STUCK_ALERT", "alert")])
        self.assertEqual(kl(d(4, 12 * H, {"last_check_ts": S + 12 * H})), [("STUCK_ALERT", "super")])

    def test_hours_param_switches_the_ruled_hours_in_and_out(self):
        # stage 3 is ruled in the file: Hour 0 at once; with hours={} the old 3 h check applies; with hours handed in these are the hours
        self.assertEqual(kinds(scheduler.due("T1", mk(3), S, timers=CUSTOM, stall={})), ["STUCK_CHECK"])        # file hours: step 0 at once
        self.assertEqual(due(mk(3), 0), [])
        self.assertEqual(kl(due(mk(3), 2 * H, hours={3: [1, 3, 5]}, timers=CUSTOM)), [("STUCK_CHECK", None)])
        self.assertEqual(kl(due(mk(3), 3 * H, hours={3: [1, 3, 5]})), [("STUCK_ALERT", "alert")])
        self.assertEqual(kl(due(mk(3), 5 * H, hours={3: [1, 3, 5]})), [("STUCK_ALERT", "super")])
        self.assertEqual(kl(due(mk(4), 8 * H, hours={3: [1, 3, 5]}, timers=dict(CUSTOM, check_every_h=100))), [("STUCK_ALERT", "alert")])      # stage 4 is not in `hours`: old rule


class RuledHours(unittest.TestCase):
    HRS = {3: [1, 3, 5], 6: [2, 4, 9], 2: [1, 2, 3]}

    def test_three_steps_for_stages_3_and_6(self):
        for stage in (3, 6):
            with self.subTest(stage=stage):
                a, b, c = self.HRS[stage]
                self.assertEqual(due(mk(stage), a * H - 1, hours=self.HRS), [])
                s0 = due(mk(stage), a * H, hours=self.HRS)
                self.assertEqual(s0[0]["event"], {"kind": "STUCK_CHECK", "scheduler": 1, "since": S, "stage": stage, "hours": a, "step": 0})
                self.assertEqual(s0[0]["order_ref"], f"SCHED-T1-STUCK_CHECK-s{stage}-{S}-step0")
                done0 = {"sched_step": 0, "last_check_ts": S + a * H}          # moved with 3.5 (Wanda 26-11 09:53), input adapted: the check step done has its check time (the machine writes both); was {"sched_step": 0}
                self.assertEqual(due(mk(stage, done0), b * H - 1, hours=self.HRS), [])
                s1 = due(mk(stage, done0), b * H, hours=self.HRS)
                self.assertEqual(s1[0]["event"], {"kind": "STUCK_ALERT", "scheduler": 1, "since": S, "stage": stage, "level": "alert", "hours": b, "step": 1})
                self.assertEqual(s1[0]["order_ref"], f"SCHED-T1-STUCK_ALERT-s{stage}-{S}-step1")
                done1 = {"sched_step": 1, "last_check_ts": S + (c * H - 1) // (a * H) * a * H}      # moved with 3.5 (Wanda 26-11 09:53), input adapted: was {"sched_step": 1} (the last 'every a h' check before c h)
                self.assertEqual(due(mk(stage, done1), c * H - 1, hours=self.HRS), [])
                s2 = due(mk(stage, done1), c * H, hours=self.HRS)
                self.assertEqual(s2[0]["event"], {"kind": "STUCK_ALERT", "scheduler": 1, "since": S, "stage": stage, "level": "super", "hours": c, "step": 2})
                self.assertEqual(s2[0]["order_ref"], f"SCHED-T1-STUCK_ALERT-s{stage}-{S}-step2")
                self.assertEqual(len(s2), 1)
                self.assertEqual(due(mk(stage, {"sched_step": 2, "last_check_ts": S + 99 * H // (a * H) * a * H}), 99 * H, hours=self.HRS), [])         # each step once (moved with 3.5 (Wanda 26-11 09:53), input adapted: was {"sched_step": 2})
                self.assertEqual(due(mk(stage, {"sched_step": 1, "last_check_ts": S + b * H}), b * H, hours=self.HRS), [])         # a step already done is not done again (moved with 3.5 (Wanda 26-11 09:53), input adapted: was {"sched_step": 1})
                self.assertEqual(due(mk(stage, {"sched_step": 0, "last_check_ts": S + a * H}), a * H, hours=self.HRS), [])      # (moved with 3.5 (Wanda 26-11 09:53), input adapted: was {"sched_step": 0})
                self.assertEqual(kl(due(mk(stage), c * H + 50 * H, hours=self.HRS)), [("STUCK_ALERT", "super")] + ([("STUCK_CHECK", None)] if stage == 6 else []))      # only the highest step due (moved with 3.5 (Wanda 26-11 09:53): was [("STUCK_ALERT", "super")]; Merged also owes the check of that step)

    def test_the_hold_time_is_off_the_ruled_clock(self):
        s = mk(3, {"paused_in_stage": 1 * H})
        self.assertEqual(due(s, 2 * H - 1, hours=self.HRS), [])
        self.assertEqual(kinds(due(s, 2 * H, hours=self.HRS)), ["STUCK_CHECK"])

    def test_the_file_hours_are_the_default(self):
        self.assertEqual(kl(scheduler.due("T1", mk(3), S + 2 * H - 1, timers=CUSTOM, stall={}, ))[0], ("STUCK_CHECK", None))
        self.assertEqual(kl(scheduler.due("T1", mk(3, {"sched_step": 0}), S + 2 * H, timers=CUSTOM, stall={})), [("STUCK_ALERT", "alert")])
        self.assertEqual(kl(scheduler.due("T1", mk(6, {"sched_step": 0}), S + 4 * H - 1, timers=CUSTOM, stall={})), [])
        self.assertEqual(kl(scheduler.due("T1", mk(6), S + 4 * H, timers=CUSTOM, stall={})), [("STUCK_CHECK", None)])
        self.assertEqual(kl(scheduler.due("T1", mk(6, {"sched_step": 0, "last_check_ts": S + 4 * H}), S + 8 * H, timers=CUSTOM, stall={})), [("STUCK_ALERT", "alert"), ("STUCK_CHECK", None)])      # moved with 3.5 (Wanda 26-11 09:53): was mk(6, {"sched_step": 0}) -> [("STUCK_ALERT", "alert")]
        third = scheduler.file_stage_hours()[6][2]                                                      # 10 h, 12 h since R10a (ALAN 25-11 12:47)
        at8 = {"sched_step": 1, "last_check_ts": S + 8 * H}                                                 # moved with 3.5 (Wanda 26-11 09:53), input adapted: was {"sched_step": 1}
        self.assertEqual(kl(scheduler.due("T1", mk(6, at8), S + third * H - 1, timers=CUSTOM, stall={})), [])
        self.assertEqual(kl(scheduler.due("T1", mk(6, at8), S + third * H, timers=CUSTOM, stall={})), [("STUCK_ALERT", "super"), ("STUCK_CHECK", None)])      # moved with 3.5 (Wanda 26-11 09:53): was [("STUCK_ALERT", "super")]

    def test_stage_2_deep_dive_steps_0_and_1_then_the_decision(self):
        h = self.HRS
        told = {"build_told": ["not checked"]}
        self.assertEqual(due(mk(2, **told), 1 * H - 1, hours=h), [])
        a = due(mk(2, **told), 1 * H, hours=h)
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0]["event"], {"kind": "DEEP_DIVE", "scheduler": 1, "since": S, "stage": 2, "hours": 1, "step": 0})
        self.assertEqual(a[0]["order_ref"], f"SCHED-T1-DEEP_DIVE-s2-{S}-step0")
        self.assertEqual(due(mk(2, {"sched_step": 0}, **told), 2 * H - 1, hours=h), [])
        b = due(mk(2, {"sched_step": 0}, **told), 2 * H, hours=h)
        self.assertEqual(len(b), 1)
        self.assertEqual((b[0]["event"]["kind"], b[0]["event"]["step"], b[0]["event"]["hours"]), ("DEEP_DIVE", 1, 2))
        self.assertEqual(b[0]["order_ref"], f"SCHED-T1-DEEP_DIVE-s2-{S}-step1")
        self.assertEqual(due(mk(2, {"sched_step": 1}, **told), 3 * H - 1, hours=h), [])
        self.assertEqual(due(mk(2, {"sched_step": 1}, **told), 99 * H, hours=h), [])       # no third review: the decision is the stop rule
        self.assertEqual(due(mk(2, {"sched_step": 0}, **told), 2 * H, hours=h)[0]["event"]["step"], 1)
        self.assertEqual(kinds(due(mk(2, {"sched_step": -1}, **told), 99 * H, hours=h)), [])      # at the decision hour the review step is None
        self.assertEqual(due(mk(2, {"sched_step": 1}, **told), 2 * H, hours=h), [])

    def test_stage_2_deep_dive_by_the_old_timer_without_ruled_hours(self):
        self.assertEqual(due(mk(2), 9 * H - 1), [])
        got = due(mk(2), 9 * H)
        self.assertEqual(got[0]["event"], {"kind": "DEEP_DIVE", "scheduler": 1, "since": S, "stage": 2, "hours": 9})
        self.assertEqual(got[0]["order_ref"], f"SCHED-T1-DEEP_DIVE-s2-{S}-1")
        self.assertEqual(due(mk(2), 20 * H)[0]["order_ref"], f"SCHED-T1-DEEP_DIVE-s2-{S}-2")
        self.assertEqual(due(mk(2, {"last_deep_dive_ts": S + 9 * H}), 17 * H), [])
        self.assertEqual(kinds(due(mk(2, {"last_deep_dive_ts": S + 9 * H}), 18 * H)), ["DEEP_DIVE"])
        self.assertEqual(kinds(due(mk(2, {"last_deep_dive_ts": S - 50 * H}), 9 * H)), ["DEEP_DIVE"])
        self.assertEqual(due(mk(2, {"last_deep_dive_ts": S - 50 * H}), 9 * H - 1), [])

    def stopping(self, **top):
        """A building row with the two zero logs at 1 h and 2 h of building, sh = [1, 2, 3] at 3 h."""
        zero = {"taken": True, "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0}
        logs = [dict(zero, ts=S + 1 * H, at=1 * H), dict(zero, ts=S + 2 * H, at=2 * H)]
        return mk(2, {"sched_step": 1}, builder={"actor": "fde-9"}, build_logs=logs, **top)

    def test_the_stop_and_the_again_window(self):
        h = self.HRS
        got = due(self.stopping(), 3 * H, hours=h)
        self.assertEqual(kinds(got), ["STAGE_RETURN"])
        self.assertEqual(got[0]["order_ref"], f"SCHED-T1-STAGE_RETURN-s2-{S}-stop{S + 2 * H}")
        self.assertIn("1 h and 2 h of building", got[0]["event"]["reason"])
        sent = {"stage_return": {"ts": S + 3 * H - 23 * H}}
        self.assertEqual(kinds(due(self.stopping(**sent), 3 * H, hours=h)), ["BUILD_KEPT"])                       # default: the file's 24 h
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 24 * H}), 3 * H, hours=h)), ["STAGE_RETURN"])
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 25 * H}), 3 * H, hours=h)), ["STAGE_RETURN"])
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 11 * H}), 3 * H, hours=h, again=10)), ["STAGE_RETURN"])
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 9 * H}), 3 * H, hours=h, again=10)), ["BUILD_KEPT"])
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 25 * H}), 3 * H, hours=h, again=30)), ["BUILD_KEPT"])
        self.assertEqual(kinds(due(self.stopping(**sent), 3 * H, hours=h, again=0)), ["BUILD_KEPT"])           # 0 means the 24 h, not 'never again'
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 25 * H}), 3 * H, hours=h, again=0)), ["STAGE_RETURN"])

    def test_the_not_checked_and_kept_lines_carry_the_hours(self):
        got = due(mk(2, {"sched_step": 1}), 3 * H + 1800, hours=self.HRS)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["event"], {"kind": "BUILD_NOT_CHECKED", "scheduler": 1, "since": S, "stage": 2, "why": "log 1 is missing", "hours": 3})
        self.assertEqual(got[0]["order_ref"], f"SCHED-T1-BUILD_NOT_CHECKED-s2-{S}-notchecked")
        kept = due(self.stopping(stage_return={"ts": S + 2 * H}), 3 * H + 1800, hours=self.HRS)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["event"]["hours"], 3)
        self.assertEqual(kept[0]["event"]["line"], "sent back once in 24 h already: for the Head")
        self.assertEqual(kept[0]["order_ref"], f"SCHED-T1-BUILD_KEPT-s2-{S}-kept-sent back once in 24 h already: for the Head")
        # again=0 is the 24 h: 24.5 h after the first return it is sent back again
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 24 * H - 1800}), 3 * H, hours=self.HRS, again=0)), ["STAGE_RETURN"])
        self.assertEqual(kinds(due(self.stopping(stage_return={"ts": S + 3 * H - 24 * H + 1800}), 3 * H, hours=self.HRS, again=0)), ["BUILD_KEPT"])

    def test_the_stage_return_leaves_nothing_else_said_about_the_row(self):
        got = due(self.stopping(), 3 * H, hours=self.HRS, stall={2: 1})
        self.assertEqual(kinds(got), ["STAGE_RETURN"])
        kept = due(self.stopping(stage_return={"ts": S + 2 * H}), 3 * H, hours=self.HRS, stall={2: 1})
        self.assertEqual(kinds(kept), ["BUILD_KEPT", "STALLED", "CHASE"])

    def test_the_stall_param_is_the_one_used_and_the_file_when_not_given(self):
        s = mk(0)
        self.assertEqual(due(s, 2 * H), [])
        got = due(s, 2 * H, stall={0: 2})
        self.assertEqual(kinds(got), ["STALLED"])
        self.assertEqual(got[0]["event"], {"kind": "STALLED", "scheduler": 1, "since": S, "stage": 0, "hours": 2})
        self.assertEqual(due(s, 2 * H - 1, stall={0: 2}), [])
        self.assertEqual(kinds(due(s, 2 * H, stall={0: 2}, hours={})), ["STALLED"])
        file_stage2 = scheduler.due("T1", mk(2, build_told=["not checked"]), S + 2 * H, timers=CUSTOM, hours={2: [30, 31, 32]})
        self.assertEqual(kinds(file_stage2), ["STALLED", "CHASE"])        # the file says stage 2 stalls after 2 h


class Balance(unittest.TestCase):
    def rows(self, **n):
        out = []
        for who, k in n.items():
            out += [mk(2, builder={"actor": who.replace("_", "-")}) for _ in range(k)]
        return out

    def test_target_gap_range_and_the_waiting_count(self):
        states = self.rows(fde_a=10, fde_b=9, fde_c=11, fde_d=1) + [mk(1), mk(1, builder={"actor": "fde-z"})] + [mk(3, builder={"actor": "fde-a"}), mk(0)]
        rep = scheduler.balance(states)
        self.assertEqual(rep, {"per_fde": {"fde-a": 10, "fde-b": 9, "fde-c": 11, "fde-d": 1}, "below_target": {"fde-b": 1, "fde-d": 9},
                               "waiting_in_stage_1": 2, "target": 10, "range": [10, 15]})
        self.assertEqual(list(rep["per_fde"]), ["fde-a", "fde-b", "fde-c", "fde-d"])

    def test_sorted_names_whatever_the_input_order(self):
        rep = scheduler.balance([mk(2, builder={"actor": "z"}), mk(2, builder={"actor": "a"}), mk(2, builder={"actor": "m"})])
        self.assertEqual(list(rep["per_fde"]), ["a", "m", "z"])
        self.assertEqual(list(rep["below_target"]), ["a", "m", "z"])

    def test_missing_closed_or_unknown_rows_and_a_building_row_without_a_builder_do_not_count(self):
        states = [None, {}, mk(2, exists=False, builder={"actor": "x"}), mk(2, closed={"k": 1}, builder={"actor": "x"}), mk(1, closed={"k": 1}),
                  mk(1, exists=False), mk(2, builder=None), mk(2, builder={"actor": "x"})]
        self.assertEqual(scheduler.balance(states), {"per_fde": {"x": 1}, "below_target": {"x": 9}, "waiting_in_stage_1": 0, "target": 10, "range": [10, 15]})

    def test_empty(self):
        self.assertEqual(scheduler.balance([]), {"per_fde": {}, "below_target": {}, "waiting_in_stage_1": 0, "target": 10, "range": [10, 15]})


class BalanceCount(unittest.TestCase):
    def test_stage_1_every_period_with_key_and_clock_parts(self):
        self.assertEqual(due(mk(1), 6 * H - 1), [])
        got = due(mk(1), 6 * H)
        self.assertEqual(got[0], {"ticket": "T1", "event": {"kind": "BALANCE_COUNT", "scheduler": 1, "since": S, "stage": 1}, "signed_by": "Scheduler",
                                  "ts": S + 6 * H, "order_ref": f"SCHED-T1-BALANCE_COUNT-s1-{S}-1"})
        self.assertEqual(due(mk(1), 13 * H)[0]["order_ref"], f"SCHED-T1-BALANCE_COUNT-s1-{S}-2")
        self.assertEqual(due(mk(1), 12 * H - 1)[0]["order_ref"], f"SCHED-T1-BALANCE_COUNT-s1-{S}-1")
        last = {"last_balance_ts": S + 6 * H}
        self.assertEqual(due(mk(1, last), 12 * H - 1), [])
        self.assertEqual(kinds(due(mk(1, last), 12 * H)), ["BALANCE_COUNT"])
        self.assertEqual(kinds(due(mk(1, {"last_balance_ts": S - 50 * H}), 6 * H)), ["BALANCE_COUNT"])      # a count before the entry counts from the entry
        self.assertEqual(due(mk(1, {"last_balance_ts": S - 50 * H}), 6 * H - 1), [])
        p = {"paused_since_balance": 3 * H}
        self.assertEqual(due(mk(1, p), 9 * H - 1), [])
        self.assertEqual(kinds(due(mk(1, p), 9 * H)), ["BALANCE_COUNT"])

    def test_the_balance_timer_by_its_own_name_and_the_file_default(self):
        self.assertEqual(due(mk(1), 6 * H - 1, timers=dict(CUSTOM, balance_every_h=7)), [])
        self.assertEqual(kinds(due(mk(1), 7 * H, timers=dict(CUSTOM, balance_every_h=7))), ["BALANCE_COUNT"])
        self.assertEqual(kinds(due(mk(1), 2 * H, timers=dict(CUSTOM, balance_every_h=2))), ["BALANCE_COUNT"])
        r4 = {"ready_escalated": 1}                                                          # said already (R4): the balance count alone
        self.assertEqual(scheduler.due("T1", mk(1, r4), S + 4 * H - 1, hours={}, stall={}), [])
        self.assertEqual(kinds(scheduler.due("T1", mk(1, r4), S + 4 * H, hours={}, stall={})), ["BALANCE_COUNT"])

    def test_no_balance_count_in_other_stages(self):
        for stage in (0, 2, 3, 4, 5, 6, 7):
            with self.subTest(stage=stage):
                self.assertNotIn("BALANCE_COUNT", kinds(due(mk(stage), 6 * H)))


class CutAlertInDue(unittest.TestCase):
    CUT = {"id": "c1", "started": S + 100, "done": False}

    def test_boundary_payload_and_key(self):
        s = lambda **c: mk(6, {"cut": dict(self.CUT, **c), "stuck_level": "super", "last_check_ts": S + 99 * H}, **{})      # noqa: E731
        self.assertEqual(due(s(), 100 + 13 * H - 1), [])
        got = due(s(), 100 + 13 * H)
        self.assertEqual(got[0], {"ticket": "T1", "event": {"kind": "CUT_ALERT", "scheduler": 1, "since": S, "stage": 6, "hours": 13, "cut": "c1"},
                                  "signed_by": "Scheduler", "ts": S + 100 + 13 * H, "order_ref": f"SCHED-T1-CUT_ALERT-s6-{S}-c1-{S + 100}"})
        self.assertEqual(due(s(), 100 + 20 * H + 1800)[0]["event"]["hours"], 20)
        self.assertEqual(due(s(done=True), 100 + 99 * H), [])
        self.assertEqual(due(s(alerted=True), 100 + 99 * H), [])
        self.assertEqual(kinds(due(s(done=None, alerted=False), 100 + 99 * H)), ["CUT_ALERT"])
        self.assertEqual(due(mk(6, {"cut": None, "stuck_level": "super", "last_check_ts": S + 99 * H}), 99 * H), [])
        self.assertEqual(due(mk(6, {"cut": {}, "stuck_level": "super", "last_check_ts": S + 99 * H}), 99 * H), [])
        self.assertEqual(due(mk(6, {"stuck_level": "super", "last_check_ts": S + 99 * H}), 99 * H), [])

    def test_stage_6_and_7_but_not_5_and_the_timer_name(self):
        f = lambda: {"cut": dict(self.CUT), "stuck_level": "super", "last_check_ts": S + 99 * H}      # noqa: E731
        for stage, expect in ((5, []), (6, ["CUT_ALERT"]), (7, ["CUT_ALERT"])):
            with self.subTest(stage=stage):
                self.assertEqual(kinds(due(mk(stage, f()), 100 + 13 * H)), expect)
        t = dict(CUSTOM, cut_alert_after_h=2)
        self.assertEqual(due(mk(7, f()), 100 + 2 * H - 1, timers=t), [])
        self.assertEqual(kinds(due(mk(7, f()), 100 + 2 * H, timers=t)), ["CUT_ALERT"])
        self.assertEqual(kinds(scheduler.due("T1", mk(7, f()), S + 100 + 6 * H, hours={}, stall={})), ["CUT_ALERT"])      # the file: 6 h
        self.assertEqual(scheduler.due("T1", mk(7, f()), S + 100 + 6 * H - 1, hours={}, stall={}), [])

    def test_a_restarted_cut_of_the_same_name_is_another_order(self):
        a = due(mk(7, {"cut": dict(self.CUT)}), 100 + 13 * H)[0]["order_ref"]
        b = due(mk(7, {"cut": dict(self.CUT, started=S + 200)}), 200 + 13 * H)[0]["order_ref"]
        self.assertNotEqual(a, b)


class CutAlertFunction(unittest.TestCase):
    def test_boundary_text_and_levels(self):
        self.assertIsNone(scheduler.cut_alert(1000, False, 1000 + 6 * H - 1))
        got = scheduler.cut_alert(1000, False, 1000 + 6 * H)
        self.assertEqual(got, {"level": "alert", "to": "Head", "text": "the cut started 6 h ago and has not completed"})
        self.assertEqual(scheduler.cut_alert(1000, False, 1000 + 7 * H + 1800)["text"], "the cut started 7 h ago and has not completed")

    def test_done_or_unstarted_is_no_alert_and_zero_is_a_start(self):
        self.assertIsNone(scheduler.cut_alert(1000, True, 1000 + 99 * H))
        self.assertIsNone(scheduler.cut_alert(1000, 1, 1000 + 99 * H))
        self.assertIsNone(scheduler.cut_alert(None, False, 99 * H))
        self.assertIsNone(scheduler.cut_alert(None, True, 99 * H))
        self.assertEqual(scheduler.cut_alert(0, False, 6 * H)["text"], "the cut started 6 h ago and has not completed")
        self.assertIsNone(scheduler.cut_alert(0, False, 6 * H - 1))

    def test_the_timer_by_name_and_the_default_from_the_file(self):
        t = dict(CUSTOM, cut_alert_after_h=2)
        self.assertIsNone(scheduler.cut_alert(1000, False, 1000 + 2 * H - 1, timers=t))
        self.assertIsNotNone(scheduler.cut_alert(1000, False, 1000 + 2 * H, timers=t))
        t = dict(CUSTOM, cut_alert_after_h=20)
        self.assertIsNone(scheduler.cut_alert(1000, False, 1000 + 19 * H, timers=t))
        self.assertIsNotNone(scheduler.cut_alert(1000, False, 1000 + 6 * H))


class Lines(unittest.TestCase):
    def test_each_alert_kind_has_its_own_line(self):
        L = scheduler.line
        self.assertEqual(L({"kind": "UNASSIGNED_ALERT", "hours": 5}, "T1"), "ticket T1: 5 h in stage 0 without a builder: Head, assign an FDE now")
        self.assertEqual(L({"kind": "STUCK_ALERT", "hours": 9, "stage": 4, "level": "alert"}, "T1"), "ticket T1: stuck 9 h in stage 4: alert")
        self.assertEqual(L({"kind": "STUCK_ALERT", "hours": 12, "stage": 5, "level": "super"}, "T1"), "ticket T1: stuck 12 h in stage 5: SUPER ALERT to the Head")
        self.assertEqual(L({"kind": "STUCK_CHECK", "hours": 4}, "T1"), "ticket T1: check, 4 h in this stage")
        self.assertEqual(L({"kind": "BALANCE_COUNT"}, "T1"), "ticket T1: waiting in stage 1 for a builder (build balance count)")
        self.assertEqual(L({"kind": "DEEP_DIVE", "hours": 6}, "T1"), "ticket T1: deep dive at 6 h in stage 2")
        self.assertEqual(L({"kind": "CUT_ALERT", "hours": 7, "cut": "c1"}, "T1"), "ticket T1: the cut c1 started 7 h ago and has not completed: alert to the Head")
        self.assertEqual(L({"kind": "UNASSIGNED_ALERT"}, "T1"), "ticket T1: ? h in stage 0 without a builder: Head, assign an FDE now")
        self.assertEqual(L({"kind": "NOPE"}, "T1"), "ticket T1: scheduler event NOPE")


if __name__ == "__main__":
    unittest.main()
