"""Item 1.10: the scheduler skeleton. The only clock: `now` is an argument. Every time rule of the design (4/8/12 h, 6 h deep dive, 2 h idle,
stage 0 over 4 h, stage 1 balance, stage 8 cut alert), hold pauses, idempotent orders, and replay that does not depend on the clock."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from helpers_engine import T, E, H1  # noqa: E402

H = 3600


def kinds(envs):
    return [e["event"]["kind"] for e in envs]


class TimeRules(unittest.TestCase):
    def test_stage_0_over_4h_assigns_an_fde_once(self):
        t = T()
        since = t.s["stage_since"]
        self.assertEqual(scheduler.due("T1", t.s, since + 4 * H - 1), [])
        envs = scheduler.due("T1", t.s, since + 4 * H)
        self.assertEqual(kinds(envs), ["UNASSIGNED_ALERT"])
        t.ts = since + 4 * H
        t.do(envs[0]["signed_by"], envs[0]["event"])
        self.assertEqual(scheduler.due("T1", t.s, since + 9 * H), [])      # once per stage entry

    def test_stages_4_and_5_still_check_every_4h_alert_at_8_super_at_12(self):
        # 24-11: stage 3 (PR open: Hour 0 / +2 / +4) and Merged (4 / 8 / 12) have their own ruled hours (the tests below); 4 and 5 keep these until Wanda confirms theirs.
        # `stage` here is the helper's STEP (the legacy numbering): step 5 reads passed and step 6 ready both are stage 5.
        for stage in (4, 5, 6):
            with self.subTest(stage=stage):
                t = T().reach(stage, size=100)
                since = t.s["stage_since"]
                self.assertEqual(scheduler.due("T1", t.s, since + 4 * H - 1), [], "nothing before 4 h")
                self.assertEqual(kinds(scheduler.due("T1", t.s, since + 4 * H)), ["STUCK_CHECK"])
                at8 = scheduler.due("T1", t.s, since + 8 * H + 1)
                self.assertEqual(sorted(kinds(at8)), ["STUCK_ALERT", "STUCK_CHECK"])
                self.assertEqual([e["event"]["level"] for e in at8 if e["event"]["kind"] == "STUCK_ALERT"], ["alert"])
                at12 = scheduler.due("T1", t.s, since + 12 * H + 1)
                self.assertEqual([e["event"]["level"] for e in at12 if e["event"]["kind"] == "STUCK_ALERT"], ["super"])      # over 12 h: super alert

    def test_stage_3_pr_open_hour_0_plus_2_plus_4(self):
        t = T(3)
        since = t.s["stage_since"]
        env = scheduler.due("T1", t.s, since)
        self.assertEqual(kinds(env), ["STUCK_CHECK"])                     # Hour 0: first noticed on the sweep
        t.ts = since
        t.do(env[0]["signed_by"], env[0]["event"])
        self.assertEqual(t.s["flags"]["sched_step"], 0)
        self.assertEqual(scheduler.due("T1", t.s, since + 2 * H - 1), [])    # one second short of +2
        a = scheduler.due("T1", t.s, since + 2 * H)
        self.assertEqual([(e["event"]["kind"], e["event"]["level"]) for e in a], [("STUCK_ALERT", "alert")])
        t.ts = since + 2 * H
        t.do(a[0]["signed_by"], a[0]["event"])
        self.assertEqual(scheduler.due("T1", t.s, since + 4 * H - 1), [])
        b = scheduler.due("T1", t.s, since + 4 * H)
        self.assertEqual([e["event"]["level"] for e in b], ["super"])
        t.ts = since + 4 * H
        t.do(b[0]["signed_by"], b[0]["event"])
        self.assertEqual(scheduler.due("T1", t.s, since + 40 * H), [])      # each step once per stage entry

    def test_stage_3_after_a_long_silence_fires_only_the_highest_step_due(self):
        t = T(3)
        since = t.s["stage_since"]
        env = scheduler.due("T1", t.s, since + 9 * H)
        self.assertEqual([(e["event"]["kind"], e["event"].get("level")) for e in env], [("STUCK_ALERT", "super")])

    def test_merged_4_8_12(self):                                         # ALAN 25-11 12:47, R10a: his D4, 12 h
        t = T(7)                                                          # step 7 = Merged (stage 6)
        self.assertEqual(t.stage, 6)
        since = t.s["stage_since"]
        self.assertEqual(scheduler.due("T1", t.s, since + 4 * H - 1), [])
        c = scheduler.due("T1", t.s, since + 4 * H)
        self.assertEqual(kinds(c), ["STUCK_CHECK"])
        t.ts = since + 4 * H
        t.do(c[0]["signed_by"], c[0]["event"])
        self.assertEqual(scheduler.due("T1", t.s, since + 8 * H - 1), [])
        d = scheduler.due("T1", t.s, since + 8 * H)
        self.assertEqual([(e["event"]["kind"], e["event"].get("level")) for e in d], [("STUCK_ALERT", "alert"), ("STUCK_CHECK", None)])      # moved with 3.5 (Wanda 26-11 09:53): was self.assertEqual([e["event"]["level"] for e in d], ["alert"])
        t.ts = since + 8 * H
        for e in d:                                                       # moved with 3.5 (Wanda 26-11 09:53): was t.do(d[0]["signed_by"], d[0]["event"]) (the alert alone)
            t.do(e["signed_by"], e["event"])
        self.assertEqual(scheduler.due("T1", t.s, since + 12 * H - 1), [])
        self.assertEqual([(e["event"]["kind"], e["event"].get("level")) for e in scheduler.due("T1", t.s, since + 12 * H)], [("STUCK_ALERT", "super"), ("STUCK_CHECK", None)])      # moved with 3.5 (Wanda 26-11 09:53): was self.assertEqual([e["event"]["level"] for e in scheduler.due("T1", t.s, since + 12 * H)], ["super"])

    def test_each_alert_fires_once_and_super_follows_alert(self):
        t = T(3)
        since = t.s["stage_since"]
        for now, expect in ((since + 2 * H + 5, "alert"), (since + 3 * H, None), (since + 4 * H + 5, "super"), (since + 30 * H, None)):
            alerts = [e for e in scheduler.due("T1", t.s, now) if e["event"]["kind"] == "STUCK_ALERT"]
            self.assertEqual([e["event"]["level"] for e in alerts] or [None], [expect])
            for e in alerts:
                t.ts = now
                t.do(e["signed_by"], e["event"])
        self.assertEqual(t.s["flags"]["stuck_level"], "super")
        self.assertEqual([a["level"] for a in t.s["flags"]["alerts"]], ["alert", "super"])

    def test_leaving_the_stage_clears_the_stuck_flag(self):
        t = T(3)
        since = t.s["stage_since"]
        t.ts = since + 9 * H
        t.do("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "stage": 3})
        self.assertEqual(t.s["flags"]["stuck_level"], "alert")
        t.green(H1)
        self.assertEqual(t.stage, 4)
        self.assertNotIn("stuck_level", t.s["flags"])

    def test_stage_2_building_2_5_6_review_second_review_then_stop_and_return(self):
        t = T(2)
        since = t.s["stage_since"]
        self.assertEqual(scheduler.due("T1", t.s, since + 2 * H - 1), [])
        # 3.8 and 3.9 (design 10.4, 10.5): with no evidence for 2 h the row also stalls and is chased; the second chase (2 h later) escalates to the Head, then no more chases
        def step(h):
            envs = scheduler.due("T1", t.s, since + h * H)
            for e in envs:
                t.ts = since + h * H - 60                    # do() adds 60 s: each event is at the hour exactly
                t.do(e["signed_by"], e["event"])
            return [(e["event"]["kind"], e["event"].get("step")) for e in envs]
        self.assertEqual(step(2), [("DEEP_DIVE", 0), ("STALLED", None), ("CHASE", None)])        # review of the build output
        t.do("CI", {"kind": "BUILD_LOG", "n": 1, "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0})      # CI's log of the 2 h check
        self.assertEqual(scheduler.due("T1", t.s, since + 4 * H - 1), [])
        self.assertEqual(step(4), [("CHASE", None)])
        self.assertEqual(t.s["loops"]["2"]["escalated"]["to"], "Head")
        self.assertEqual(scheduler.due("T1", t.s, since + 5 * H - 1), [])
        self.assertEqual(step(5), [("DEEP_DIVE", 1)])                                             # second review
        t.ts = since + 5 * H + 120 - 60
        t.do("CI", {"kind": "BUILD_LOG", "n": 2, "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0})
        self.assertEqual(scheduler.due("T1", t.s, since + 6 * H - 1), [])
        self.assertEqual(step(6), [("STAGE_RETURN", None)])                                          # 3.12 (ruled 25-11 00:35): both logs say zero: stop, back to Ready to build
        self.assertEqual((t.stage, t.s["loops"]["2"]["escalated"]["to"]), (1, "Head"))            # ... and the count is kept for this return (C); it was reset before
        busy = T(2)
        busy.ts = busy.s["stage_since"] + 5 * H + 1800
        busy.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1, "size": 10})         # activity 30 minutes before the third step
        busy.do("Scheduler", {"kind": "DEEP_DIVE", "step": 0})
        busy.do("Scheduler", {"kind": "DEEP_DIVE", "step": 1})
        self.assertEqual([e["event"]["kind"] for e in scheduler.due("T1", busy.s, busy.s["stage_since"] + 6 * H)], ["BUILD_NOT_CHECKED"])      # no stop; its logs are missing, which is said (25-11 ruling B)

    def test_a_released_builder_returns_the_ticket_to_stage_1_with_the_evidence(self):
        t = T(2)
        since = t.s["stage_since"]
        for n, h in ((1, 2), (2, 5)):                                                 # the stop needs its two logs (25-11, ruling B)
            t.ts = since + h * H
            t.do("CI", {"kind": "BUILD_LOG", "n": n, "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0})
        for e in scheduler.due("T1", t.s, since + 6 * H):
            t.ts = since + 6 * H
            t.do(e["signed_by"], e["event"])
        self.assertEqual(t.stage, 1)
        self.assertEqual(t.s["blocked_by"], "builder released")      # the void line (BUILDER.json, Wanda 12:42) now says why
        self.assertIsNone(t.s["closed"])                                              # never deleted, never closed
        self.assertEqual(t.s["lint"]["hash"], t.s["body_hash"])                       # the earlier evidence is still there

    def test_stage_1_balance_count_every_4h_and_the_report(self):
        t = T(1)
        since = t.s["stage_since"]
        self.assertEqual(kinds(scheduler.due("T1", t.s, since + 4 * H)), ["BALANCE_COUNT", "READY_ESCALATED"])      # R4 (ALAN 25-11 12:47), was the count alone
        states = [T(2).s for _ in range(3)] + [T(1).s]
        rep = scheduler.balance(states)
        self.assertEqual(rep["per_fde"], {"fde-9": 3})
        self.assertEqual(rep["below_target"], {"fde-9": 7})
        self.assertEqual(rep["waiting_in_stage_1"], 1)

    def test_stage_8_cut_alert_after_6h(self):
        self.assertIsNone(scheduler.cut_alert(1000, False, 1000 + 6 * H - 1))
        self.assertEqual(scheduler.cut_alert(1000, False, 1000 + 6 * H)["to"], "Head")
        self.assertIsNone(scheduler.cut_alert(1000, True, 1000 + 20 * H))
        self.assertIsNone(scheduler.cut_alert(None, False, 99999))


class Pauses(unittest.TestCase):
    def test_a_held_ticket_is_paused_a_pinned_one_is_not(self):
        t = T(3)
        since = t.s["stage_since"]
        t.ts = since + 60
        t.do("Head", {"kind": "HOLD", "reason": "freeze"})
        hold = since + 120                                                # HOLD signed at since + 60 + 60 (T.do adds 60)
        held_due = scheduler.due("T1", t.s, since + 100 * H)
        self.assertEqual(held_due, [{"ticket": "T1", "event": {"kind": "HOLD_OLD", "scheduler": 1, "day": 1, "hold_since": hold, "hours": 99, "why": "freeze"}, "signed_by": "Scheduler",
                                     "ts": since + 100 * H, "order_ref": f"SCHED-T1-HOLD_OLD-{hold}-day1"}])      # moved with A21 (Jarvis 26-11 03:28): was self.assertEqual(scheduler.due("T1", t.s, since + 100 * H), [])
        self.assertEqual([k for k in kinds(held_due) if k in ("CHASE", "STALLED", "STUCK_ALERT", "STUCK_CHECK", "STAGE_RETURN", "BUILDER_RELEASED")], [])      # the hold still pauses every clock: no chase, no STUCK, no stage move
        p = T(3)
        p.do("Human", {"kind": "PIN", "reason": "x", "expires": 4_000_000_000})
        self.assertNotEqual(scheduler.due("T1", p.s, p.s["stage_since"] + 9 * H), [])

    def test_the_time_on_hold_is_taken_off_the_clock(self):
        t = T(4)                                                          # stage 4 keeps the old 4/8/12 hours (stage 3 has its own ruled hours since 24-11)
        since = t.s["stage_since"]
        t.ts = since + 60
        t.do("Head", {"kind": "HOLD", "reason": "freeze"})
        t.ts = since + 60 + 7 * H
        t.do("Head", {"kind": "RESUME"})
        self.assertEqual(t.s["flags"]["paused_in_stage"], 7 * H)
        self.assertEqual([e for e in scheduler.due("T1", t.s, since + 9 * H) if e["event"]["kind"] == "STUCK_ALERT"], [])     # 9 h - 7 h held = 2 h
        self.assertTrue([e for e in scheduler.due("T1", t.s, since + 15 * H + 70) if e["event"]["kind"] == "STUCK_ALERT"])

    def test_a_closed_ticket_has_no_clock(self):
        t = T(3)
        t.do("Head", {"kind": "CLOSE", "close_kind": "superseded", "ref": "T9", "reason": "dup"})
        self.assertEqual(scheduler.due("T1", t.s, t.s["stage_since"] + 99 * H), [])


class OnTheDatabase(unittest.TestCase):
    def build(self):
        con = db.migrate(db.connect())
        for i, stage in enumerate((0, 1, 2, 3, 4, 6)):
            t = T().reach(stage)
            for n, (by, ev, ts) in enumerate(t.log):
                ledger.submit(con, dict(ticket=f"T{i}", event=ev, signed_by=by, order_ref=f"o{n}", ts=ts))
        return con

    def test_running_twice_at_the_same_time_adds_nothing_the_second_time(self):
        con = self.build()
        now = 1_700_000_000 + 13 * H
        first = scheduler.run_once(con, now)
        self.assertGreater(first["accepted"], 0)
        self.assertEqual(first["rejected"], 0)
        second = scheduler.run_once(con, now)
        self.assertEqual(second["accepted"], 0)
        self.assertEqual(second["emitted"], second["duplicate"] + second["rejected"] + 0)

    def test_later_runs_escalate_and_each_step_is_recorded(self):
        con = self.build()
        base = 1_700_000_000
        for hours in (5, 9, 13, 14, 20):
            scheduler.run_once(con, base + hours * H)
        levels = [r["event"] for r in con.execute("SELECT event FROM events WHERE signed_by='Scheduler' AND event LIKE '%STUCK_ALERT%' AND ticket='T4' ORDER BY seq")]
        self.assertEqual([re.search(r'"level":"(\w+)"', e).group(1) for e in levels], ["alert", "super"])

    def test_replay_does_not_depend_on_when_the_scheduler_ran(self):
        con = self.build()
        base = 1_700_000_000
        for hours in (5, 9, 13):
            scheduler.run_once(con, base + hours * H)
        live = [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]
        ledger.rebuild(con)
        self.assertEqual([dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")], live)

    def test_the_scheduler_module_reads_no_clock(self):
        src = (Path(__file__).resolve().parent.parent / "bifrost" / "scheduler.py").read_text(encoding="utf-8")
        code = "\n".join(l for l in src.splitlines() if not l.strip().startswith(("#", '"""')))
        self.assertIsNone(re.search(r"\b(import time|import datetime|from datetime|time\.time|datetime\.now|\.utcnow|\.now\()", code))


if __name__ == "__main__":
    unittest.main()
