"""P3-03 and P3-04, the parts test_p3_sweep.py does not pin.
P3-03 (sweep output = envelopes handed to the gateway): an envelope of every kind the sweep prints passes the real validation and the gateway takes it in whole (replay: applied N,
rejected 0, conflict 0); a rung whose tick alone was taken in is handed over again and the replay of it is counted; with --queue the command writes only to the outbox.
P3-04 (held rows get one daily "held N days" line): the rule is 24 HOURS ELAPSED since the hold was set, not a calendar day: the code is days = (now - since) // 86400, so a sweep that
crosses midnight Dubai inside the first 24 hours gives no line. The design (Framework Design, "Rules for the engine") says "one daily 'held N days' line" and does not say which day.
A sweep that first runs after an outage gives ONE line with the days then, none for the days skipped. These tests pin the shipped behaviour; they change nothing in the sweep."""
import datetime
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

from tests import test_p3_sweep as base

ENGINE, T0, H, DAY = base.ENGINE, base.T0, base.H, 86400


class Held(base.Case):
    def held_row(self, ticket="1800"):
        self.build(ticket)
        self.put(ticket, "HOLD_SET", T0 + 1 * H, 2, actor="x", reason="waiting for a decision")
        return T0 + 1 * H                                              # `since`: the hold is set at the time of its event

    def sweep_at(self, secs, ticket="1800", write=True):
        """One sweep at `secs` (seconds, not hours); with `write` the gateway takes the envelopes in and the replay is checked."""
        self.now = max(self.now, secs)
        out = [e for e in self.sweep.sweep(self.path, secs, measure=self.measure) if e["ticket"] == ticket]
        if write:
            for e in out:
                self.assertEqual(self.dume.problems(e, numbered=False), [], e)
                self.dume.queue_out(self.path, e, secs)
            res = self.gw.replay()
            self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (len(out), 0, 0), res)
        return out

    def lines(self, ticket="1800"):
        return [json.loads(r[0])["days"] for r in self.gw.con.execute("SELECT body FROM event_log WHERE ticket = ? AND kind = 'HELD_LINE' ORDER BY id", (ticket,))]


class P303EveryKindIsTakenIn(Held):
    def test_an_envelope_of_every_kind_the_sweep_prints_is_valid_and_the_gateway_takes_it_in_whole(self):
        self.build("1800")                                             # build: tick, progress, reassigned (hour 2), stopped and escalated (hour 4)
        self.build("1801")
        self.put("1801", "BUILD_EXIT_CHECKED", T0, 3, checks={"ci": {"result": "not checked", "blocking": True}})      # qa: start due, rerun due, escalated
        self.build("1802")
        self.put("1802", "QA_PASSED", T0, 4)                           # merge: queue due
        self.measures[("1802", "merge_queue")] = {"state": "queued", "position": 3}
        self.build("1803")
        self.put("1803", "HOLD_SET", T0 + 1, 2, actor="x", reason="r")  # held: a held line a day later
        seen = set()
        for hour in (0, 1, 2, 3, 4, 25):
            self.now = T0 + hour * H
            out = self.sweep.sweep(self.path, self.now, measure=self.measure)
            self.assertTrue(out, hour)
            for e in out:
                self.assertEqual(self.dume.problems(e, numbered=False), [], e)
                self.dume.queue_out(self.path, e, self.now)
            res = self.gw.replay()
            self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (len(out), 0, 0), (hour, res))
            seen |= {e["event"]["kind"] for e in out}
        self.assertTrue({"HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_REASSIGNED", "BUILD_STOPPED", "ESCALATED", "QA_CHECK_START_DUE", "QA_CHECK_RERUN_DUE",
                         "MERGE_QUEUE_DUE", "HELD_LINE"} <= seen, seen)

    def test_a_ticket_that_cannot_be_swept_gives_an_envelope_that_is_valid_and_taken_in(self):
        self.put("1750", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.put("1750", "HOLD_SET", T0, 0, reason="x")
        self.gw.con.execute("UPDATE ticket_state SET state = json_set(state, '$.hold', 'x') WHERE ticket = '1750'")      # a hold the sweep cannot read, the gateway can still fold onto
        self.gw.con.commit()
        self.now = T0 + 26 * H                                         # the gateway refuses an event dated ahead of its clock
        out = self.sweep.sweep(self.path, self.now)
        self.assertEqual([e["event"]["kind"] for e in out], ["SWEEP_NOT_CHECKED"])
        self.assertEqual(self.dume.problems(out[0], numbered=False), [])
        self.dume.queue_out(self.path, out[0], self.now)
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (1, 0, 0), res)

    def test_a_tick_taken_in_alone_and_the_rest_handed_over_again_is_counted_by_the_replay(self):
        self.build()
        self.run_sweep(0)
        out = self.run_sweep(2, write=False)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_REASSIGNED"])
        self.dume.queue_out(self.path, out[0], self.now)
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (1, 0, 0), res)       # the tick alone
        again = self.sweep.sweep(self.path, self.now, measure=self.measure)
        self.assertEqual(again, out[1:])
        for e in again:
            self.dume.queue_out(self.path, e, self.now)
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (2, 0, 0), res)       # the two that were missing, the tick not again
        self.assertEqual(self.sweep.sweep(self.path, self.now, measure=self.measure), [])


class P303QueueFlag(Held):
    def test_with_queue_the_command_writes_only_to_the_outbox_and_the_gateway_takes_it_in(self):
        self.build()
        self.put("1801", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.gw.close()
        con = sqlite3.connect(self.path)
        events = con.execute("SELECT count(*) FROM event_log").fetchone()[0]
        con.close()
        r = subprocess.run([sys.executable, "-m", "bifrost.sweep", self.path, "--now", str(T0), "--queue"], cwd=str(ENGINE), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        printed = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual(len(printed), 3)                              # tick + progress for the build, tick for the backlog row
        con = sqlite3.connect(self.path)
        try:
            self.assertEqual(con.execute("SELECT count(*) FROM event_log").fetchone()[0], events)         # nothing in the ledger
            self.assertEqual(con.execute("SELECT count(*) FROM outbox WHERE status = 'pending'").fetchone()[0], 3)
        finally:
            con.close()
        gw = self.dume.Gateway(self.path, now=lambda: T0 + H, decide=base.decide)
        try:
            res = gw.replay()
            self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (3, 0, 0), res)
            self.assertEqual(gw.con.execute("SELECT count(*) FROM event_log").fetchone()[0], events + 3)
        finally:
            gw.close()


class P304OneLinePerDay(Held):
    def test_exactly_one_held_line_per_held_row_per_day_counted_in_the_ledger(self):
        since = self.held_row()
        self.assertEqual(self.lines(), [])
        for hour, total in ((23, []), (25, [1]), (30, [1]), (47, [1]), (49, [1, 2])):
            self.sweep_at(T0 + hour * H)
            self.sweep_at(T0 + hour * H)                               # the same hour swept twice adds nothing
            self.assertEqual(self.lines(), total, hour)
        self.assertEqual(since, T0 + H)

    def test_a_held_line_names_its_row_only_and_other_tickets_hold_their_own_one(self):
        self.held_row("1800")
        self.held_row("1801")
        self.sweep_at(T0 + 30 * H, "1800")
        self.assertEqual((self.lines("1800"), self.lines("1801")), ([1], []))      # 1801 was not taken in here: only the swept ticket's envelopes were written
        self.sweep_at(T0 + 30 * H, "1801")
        self.assertEqual((self.lines("1800"), self.lines("1801")), ([1], [1]))

    def test_the_24_hour_boundary_is_exact(self):
        since = self.held_row()
        self.assertEqual(self.sweep_at(since + DAY - 1, write=False), [])
        out = self.sweep_at(since + DAY, write=False)
        self.assertEqual([(e["event"]["days"], e["event"]["line"]) for e in out], [(1, "held 1 day: waiting for a decision")])
        self.assertEqual(out[0]["ts"], since + DAY)
        self.assertEqual(self.sweep_at(since + 2 * DAY - 1, write=False)[0]["event"]["days"], 1)
        self.assertEqual(self.sweep_at(since + 2 * DAY, write=False)[0]["event"]["line"], "held 2 days: waiting for a decision")

    def test_a_held_row_with_no_reason_gives_the_no_reason_given_line_and_a_blank_reason_does_too_but_a_space_does_not(self):
        for ticket, body, tail in (("1800", {}, "no reason given"), ("1801", {"reason": ""}, "no reason given"), ("1802", {"reason": None}, "no reason given"), ("1803", {"reason": "  "}, "  ")):
            self.build(ticket)
            self.put(ticket, "HOLD_SET", T0 + H, 2, actor="x", **body)
            since = T0 + H
            self.assertEqual(self.sweep_at(since + DAY - 1, ticket, write=False), [])
            out = self.sweep_at(since + DAY, ticket, write=False)
            self.assertEqual([e["event"]["line"] for e in out], [f"held 1 day: {tail}"], ticket)
            out = self.sweep_at(since + 2 * DAY, ticket, write=False)
            self.assertEqual([e["event"]["line"] for e in out], [f"held 2 days: {tail}"], ticket)

    def test_a_sweep_that_crosses_midnight_dubai_inside_the_first_24_hours_gives_no_line(self):
        """The rule is 24 hours elapsed since the hold, not a calendar day: midnight Dubai passing does not make a day."""
        self.build()
        d = datetime.datetime.fromtimestamp(T0 + 12 * H, self.sweep.DUBAI)
        midnight = int((d + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        since = midnight - 3 * H
        self.put("1800", "HOLD_SET", since, 2, actor="x", reason="r")
        self.assertEqual(self.sweep_at(midnight + 1, write=False), [])            # a new calendar day, 3 hours held
        self.assertEqual(self.sweep_at(midnight + 20 * H, write=False), [])       # 23 hours held
        self.assertEqual(len(self.sweep_at(since + DAY, write=False)), 1)         # 24 hours held, a day later in the calendar

    def test_a_sweep_that_first_runs_after_an_outage_gives_one_line_for_the_days_then(self):
        since = self.held_row()
        out = self.sweep_at(since + 3 * DAY + 100)
        self.assertEqual([(e["event"]["days"], e["event"]["line"]) for e in out], [(3, "held 3 days: waiting for a decision")])
        self.assertEqual(out[0]["ts"], since + 3 * DAY)                # the line belongs to its day, not to the sweep's clock
        self.assertEqual(self.lines(), [3])                            # none for day 1 and day 2
        self.assertEqual(self.sweep_at(since + 3 * DAY + H), [])
        self.sweep_at(since + 4 * DAY)
        self.assertEqual(self.lines(), [3, 4])


if __name__ == "__main__":
    unittest.main()
