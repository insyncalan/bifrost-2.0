"""N4(b) (Wanda 26-11 06:22, WO-M22564 item 5, PROVISIONAL): "cut alert silent in a hold = as built; held time comes off the cut clock: build it with a test."
Before this file (scheduler.py `due`, the CUT_ALERT line): the 6 h of an open cut were wall time from CUT_STARTED, a hold was not taken off; a held row says nothing (only the A21 lines).
Built here: the 6 h count only the time the ticket was not held, as the other clocks (core.mjs endHold: 'a hold pauses each clock only for the part of it that the clock was running'):
the held part of the cut is kept on the cut (flags.cut.paused, seconds) when the hold ends, and the scheduler takes it off. The alert stays silent while held (pinned here, as built)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
SET = {"kind": "SET_HOLD", "why": "waiting for the vendor", "release_condition": "vendor answers"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "vendor answered"}
HOLD = {"kind": "HOLD", "reason": "the Head holds it"}
RESUME = {"kind": "RESUME", "reason": "the Head resumes it"}
PAIRS = {"SET_HOLD/CLEAR_HOLD": (SET, CLEAR), "HOLD/RESUME": (HOLD, RESUME)}


class Row:
    """A ticket at `step` on a fresh ledger; every event goes through ledger.submit (the door)."""

    def __init__(self, case, step=8, log=None):
        self.case, self.con, self.n = case, db.migrate(db.connect()), 0
        t = XT(step)
        for by, ev, ts in (log or t.log):
            case.assertEqual(self.send(by, ev, ts)["status"], "accepted")
        self.t0 = t.ts + H

    def send(self, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": ts}, XE)

    def ok(self, by, ev, ts):
        got = self.send(by, ev, ts)
        self.case.assertEqual(got["status"], "accepted", got)

    def alerts(self):
        return [e for e in (json.loads(r[0]) for r in self.con.execute("SELECT event FROM events ORDER BY seq")) if e["kind"] == "CUT_ALERT"]

    def ctx(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])["context"]

    def first_alert_at(self, start, end, step=60):
        """Sweep every `step` s from start to end; the time of the first sweep that sent a CUT_ALERT (None if none)."""
        for now in range(start, end + 1, step):
            scheduler.run_once(self.con, now, XE)
            if self.alerts():
                return now
        return None


class HeldTimeOffTheCutClock(unittest.TestCase):
    def test_a_cut_open_6h_with_a_2h_hold_inside_alerts_at_8h_not_6h(self):
        for name, (on, off) in PAIRS.items():
            with self.subTest(pair=name):
                r = Row(self)
                r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0)
                r.ok("Head", on, r.t0 + 2 * H)
                r.ok("Head", off, r.t0 + 4 * H)
                self.assertEqual(r.ctx()["flags"]["cut"].get("paused"), 2 * H, "the held part of the cut is kept on the cut")
                scheduler.run_once(r.con, r.t0 + 6 * H, XE)
                self.assertEqual(r.alerts(), [], "6 h of wall time is 4 h of cut time: no alert")
                self.assertEqual(r.first_alert_at(r.t0 + 6 * H, r.t0 + 9 * H), r.t0 + 8 * H, "the first sweep that alerts is at 8 h of wall time (6 h not held)")
                self.assertEqual([(e["cut"], e["hours"]) for e in r.alerts()], [("a", 8)], "one alert; hours is the wall time since the start, as the line says ('started 8 h ago')")
                scheduler.run_once(r.con, r.t0 + 12 * H, XE)
                self.assertEqual(len(r.alerts()), 1, "once")

    def test_the_6h_mark_inside_a_hold_moves_by_the_whole_hold(self):
        r = Row(self)
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0)
        r.ok("Head", SET, r.t0 + 5 * H)
        for h in (6, 7, 8):
            scheduler.run_once(r.con, r.t0 + h * H, XE)
        self.assertEqual(r.alerts(), [], "silent while held (as built)")
        r.ok("Head", CLEAR, r.t0 + 9 * H)
        self.assertEqual(r.first_alert_at(r.t0 + 9 * H, r.t0 + 11 * H), r.t0 + 10 * H, "5 h before the hold + 1 h after it")

    def test_a_hold_that_ends_after_6h_of_cut_time_alerts_at_once_after_the_hold(self):
        r = Row(self)
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0)
        r.ok("Head", SET, r.t0 + 7 * H)                                   # no sweep ran between 6 h and 7 h: 7 h of cut time, not yet alerted
        for h in (8, 9):
            scheduler.run_once(r.con, r.t0 + h * H, XE)
        self.assertEqual(r.alerts(), [], "silent while held (as built), though 7 h of cut time have run")
        r.ok("Head", CLEAR, r.t0 + 10 * H)
        self.assertEqual(r.ctx()["flags"]["cut"].get("paused"), 3 * H)
        scheduler.run_once(r.con, r.t0 + 10 * H, XE)
        self.assertEqual([(e["cut"], e["hours"]) for e in r.alerts()], [("a", 10)], "the first sweep after the hold alerts")

    def test_a_hold_before_the_cut_starts_counts_only_from_the_start(self):
        r = Row(self)
        r.ok("Head", SET, r.t0)
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0 + 3 * H)
        r.ok("Head", CLEAR, r.t0 + 4 * H)
        self.assertEqual(r.ctx()["flags"]["cut"].get("paused"), H, "only the part of the hold after the cut started")
        self.assertEqual(r.first_alert_at(r.t0 + 9 * H, r.t0 + 11 * H), r.t0 + 10 * H, "start 3 h + 1 h held + 6 h")

    def test_a_hold_after_the_cut_is_done_adds_nothing_and_a_new_cut_starts_at_zero(self):
        r = Row(self)
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0)
        r.ok("Head", SET, r.t0 + H)
        r.ok("Head", CLEAR, r.t0 + 2 * H)
        r.ok("Head", {"kind": "CUT_DONE"}, r.t0 + 3 * H)
        r.ok("Head", SET, r.t0 + 4 * H)
        r.ok("Head", CLEAR, r.t0 + 5 * H)
        self.assertEqual(r.ctx()["flags"]["cut"].get("paused"), H, "a done cut has no clock")
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "b"}, r.t0 + 6 * H)
        self.assertNotIn("paused", r.ctx()["flags"]["cut"], "the held time of cut a is not carried to cut b")
        self.assertEqual(r.first_alert_at(r.t0 + 12 * H - 120, r.t0 + 13 * H), r.t0 + 12 * H)
        self.assertEqual([e["cut"] for e in r.alerts()], ["b"])

    def test_two_holds_add_up(self):
        r = Row(self)
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0)
        r.ok("Head", SET, r.t0 + H)
        r.ok("Head", CLEAR, r.t0 + 2 * H)
        r.ok("Head", HOLD, r.t0 + 3 * H)
        r.ok("Head", RESUME, r.t0 + 5 * H)
        self.assertEqual(r.ctx()["flags"]["cut"].get("paused"), 3 * H)
        self.assertEqual(r.first_alert_at(r.t0 + 8 * H, r.t0 + 10 * H), r.t0 + 9 * H)

    def test_a_hold_across_the_step_from_6_to_7_stays_off_the_cut_clock(self):
        """Leaving a stage clears flags.holds and paused_in_stage (core.mjs: 'leaving a stage clears its stuck flag and its hour steps'); the cut is of the row, not of the stage.
        The facts of the step (DONE_CHECK, TAG_OBSERVED, TAG_CHECK) land inside the hold; the row moves to 7 at the clear."""
        t7, t8 = XT(7).log, XT(8).log
        r = Row(self, log=t7)
        t0 = t7[-1][2] + H
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, t0)
        r.ok("Head", SET, t0 + H)
        for n, (by, ev, _) in enumerate(t8[len(t7):]):
            r.ok(by, ev, t0 + H + 60 * (n + 1))
        self.assertEqual(r.ctx()["stage"], 6, "a hold holds the stage: the row moves at the clear")
        r.ok("Head", CLEAR, t0 + 3 * H)
        self.assertEqual(r.ctx()["stage"], 7)
        self.assertNotIn("holds", r.ctx()["flags"], "the stage's hold list went with the stage")
        self.assertEqual(r.ctx()["flags"]["cut"].get("paused"), 2 * H)
        r.t0 = t0
        self.assertEqual(r.first_alert_at(t0 + 7 * H, t0 + 9 * H), t0 + 8 * H)


class Rebuild(unittest.TestCase):
    def test_a_rebuild_gives_the_same_cut_and_the_same_alert_time(self):
        r = Row(self)
        r.ok("Head", {"kind": "CUT_STARTED", "cut": "a"}, r.t0)
        r.ok("Head", SET, r.t0 + 2 * H)
        r.ok("Head", CLEAR, r.t0 + 4 * H)
        before = r.ctx()
        r.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps({"status": "active", "value": {}, "context": {}}),))      # throw the row away: the rebuild makes it from the log alone
        ledger.rebuild(r.con, XE)
        after = r.ctx()
        self.assertEqual(after["flags"]["cut"], before["flags"]["cut"])
        self.assertEqual(after["flags"]["cut"].get("paused"), 2 * H)
        self.assertEqual(after, before, "the rebuilt row is the row")
        scheduler.run_once(r.con, r.t0 + 6 * H, XE)
        self.assertEqual(r.alerts(), [])
        self.assertEqual(r.first_alert_at(r.t0 + 8 * H - 120, r.t0 + 9 * H), r.t0 + 8 * H)


class PureDue(unittest.TestCase):
    """due() alone, no ledger: the clock is wall time less flags.cut.paused, and a held row is silent whatever the cut time."""
    T = {"cut_alert_after_h": 6, "stage0_assign_after_h": 4, "balance_every_h": 4, "stage1_escalate_after_h": 4, "deep_dive_every_h": 6, "alert_after_h": 8, "super_alert_after_h": 12, "check_every_h": 4}

    def state(self, **cut):
        return {"exists": True, "closed": False, "stage": 7, "stage_since": 0, "flags": {"cut": {"id": "a", "started": 0, "done": None, **cut}, "last_check_ts": 10 ** 9}, "held": None}

    def kinds(self, st, now):
        return [e["event"]["kind"] for e in scheduler.due("T", st, now, timers=self.T, hours={}, stall={})]

    def test_paused_is_taken_off(self):
        self.assertNotIn("CUT_ALERT", self.kinds(self.state(paused=2 * H), 8 * H - 1))
        self.assertIn("CUT_ALERT", self.kinds(self.state(paused=2 * H), 8 * H))
        self.assertIn("CUT_ALERT", self.kinds(self.state(), 6 * H), "no hold: 6 h as before")

    def test_held_is_silent_whatever_the_cut_time(self):
        st = self.state()
        st["held"] = {"since": 7 * H, "reason": "x"}
        self.assertNotIn("CUT_ALERT", self.kinds(st, 30 * H))


if __name__ == "__main__":
    unittest.main()
