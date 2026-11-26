"""Plan box 9.6 (docs/bifrost-2.0-build-plan-24-11.md:168): replay test for the row 1523 case. A SET_HOLD by the Head at 18:08 (Dubai, 25-11-2026), SET_WAITING_ON #1594
then #1602, then no build line; the machine reports hold and waiting_on, never stalled, and the rebuild from events gives the same work_state.
Order of the work states when more than one could apply: hold, waiting_on, ... (xstate/core.mjs:255-262), so the row reads "hold" all along, with the wait beside it.
Everything goes through ledger.submit (one transaction, the real write path) and scheduler.run_once (the real sweep); the rebuild is ledger.rebuild (drop tickets, replay events).
LIMIT: one ticket, scratch in-memory database, the XState machine through the shared XEngine; stage 2 is the only stage with a ruled quiet time (BUILDER.json stall_after_h {2: 2});
"no build line" is read two ways: no evidence event at all (Sweeps), and CI build logs that say zero (ZeroLogs, the 3.12 stop rule). The sweeps run hourly to 72 h after the hold;
nothing after 72 h is checked. No clear of the hold or of the wait is part of the box and none is tested here."""
import datetime
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import POINTS, XE  # noqa: E402

H = 3600
DXB = datetime.timezone(datetime.timedelta(hours=4))


def dubai(day, hh, mm):
    return int(datetime.datetime(2026, 11, day, hh, mm, tzinfo=DXB).timestamp())


HOLD_AT = dubai(25, 18, 8)                       # 1795615680
WAIT_1594_AT = dubai(25, 18, 15)
WAIT_1602_AT = dubai(25, 18, 40)
WORK = ("work_state", "hold_by", "hold_why", "hold_release_condition", "hold_since", "waiting_on_target", "waiting_on_since", "waiting_on_set_by")
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


class Row1523:
    """Ticket 1523 on a scratch database: created, signed ready and given to a builder on 25-11 (stage 2, Building), no build evidence ever."""

    def __init__(self):
        self.con = db.migrate(db.connect())
        self.n = 0
        self.send("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm-1"}, dubai(25, 14, 0))
        self.send("FDE", {"kind": "REVIEW_APPROVE", "hash": self.s["body_hash"], "actor": "fde-2", "lint_ok": True}, dubai(25, 15, 0))
        self.send("Product Manager", {"kind": "READY_SIGNED", "hash": self.s["body_hash"]}, dubai(25, 16, 0))
        self.send("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": self.s["body_hash"]}, dubai(25, 17, 0))
        assert self.s["stage"] == 2 and self.s["stage_since"] == dubai(25, 17, 0), self.s["stage"]

    def send(self, by, ev, ts):
        self.n += 1
        got = ledger.submit(self.con, {"ticket": "1523", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": ts}, XE, ts)
        assert got["status"] == "accepted", got
        return got

    @property
    def s(self):
        return view(ledger.load_state(self.con, "1523"))

    def row(self):
        r = self.con.execute(f"SELECT {', '.join(WORK)} FROM tickets WHERE ticket='1523'").fetchone()
        return dict(zip(WORK, tuple(r)))

    def the_box(self):
        """The box's sequence: the hold FIRST, then #1594, then #1602. -> the row after each step."""
        steps = []
        self.send("Head", {"kind": "SET_HOLD", "why": "held by the Head", "release_condition": "#1602 pushed"}, HOLD_AT)
        steps.append(self.row())
        self.send("Head", {"kind": "SET_WAITING_ON", "target": "#1594", "since": WAIT_1594_AT, "set_by": "Head"}, WAIT_1594_AT)
        steps.append(self.row())
        self.send("Head", {"kind": "SET_WAITING_ON", "target": "#1602", "since": WAIT_1602_AT, "set_by": "Head"}, WAIT_1602_AT)
        steps.append(self.row())
        return steps

    def scheduler_kinds(self):
        return [k for (k,) in self.con.execute("SELECT json_extract(event,'$.kind') FROM events WHERE signed_by='Scheduler' ORDER BY seq")]

    def rebuilt_equal(self):
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, XE)
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] == was


def held(wait_target, wait_since):
    return {"work_state": "hold", "hold_by": "Head", "hold_why": "held by the Head", "hold_release_condition": "#1602 pushed", "hold_since": HOLD_AT,
            "waiting_on_target": wait_target, "waiting_on_since": wait_since, "waiting_on_set_by": "Head" if wait_target else None}


LINE = "1523: 2 Building · hold (Head, held by the Head, waits #1602)"


class TheSequence(unittest.TestCase):
    def test_hold_at_18_08_then_1594_then_1602_reads_hold_at_every_step(self):
        t = Row1523()
        self.assertEqual(t.row()["work_state"], "queued")                                   # before the hold: a stage 2 row with no evidence
        self.assertEqual(t.the_box(), [held(None, None), held("#1594", WAIT_1594_AT), held("#1602", WAIT_1602_AT)])
        self.assertEqual(t.s["waiting_on"]["target"], "#1602")                              # the later wait replaced the earlier (core.mjs:951)
        self.assertEqual(scheduler.state_line("1523", t.s, WAIT_1602_AT), LINE)            # the report names the hold and the wait
        self.assertTrue(t.rebuilt_equal())


class Sweeps(unittest.TestCase):
    def test_hourly_sweeps_to_72_h_never_stall_and_the_row_stays_hold_waiting_1602(self):
        t = Row1523()
        t.the_box()
        seen = []
        for h in range(1, 73):                                                              # 19:08 on 25-11 to 18:08 on 28-11, past the 2 h quiet time 36 times over
            now = HOLD_AT + h * H
            res = scheduler.run_once(t.con, now, XE)
            seen.append((res["emitted"], res["accepted"], res["rejected"]))
            self.assertEqual(t.row(), held("#1602", WAIT_1602_AT), h)
            self.assertEqual(scheduler.build_activity(t.con, now), [("1523", LINE, False)], h)
            self.assertEqual(scheduler.stalled_and_chase("1523", t.s, now), [], h)
        self.assertEqual(seen, [(0, 0, 0)] * 71 + [(1, 1, 0)])                             # nothing to the row but, at 72 h of the hold, A21's one daily line (Jarvis 26-11 03:28)
        self.assertEqual(t.scheduler_kinds(), ["HOLD_OLD"])                                 # no STALLED (and nothing else) written by the Scheduler; HOLD_OLD is ruling A21's line
        self.assertEqual(t.con.execute("SELECT COUNT(*) FROM events WHERE json_extract(event,'$.kind')='STALLED'").fetchone()[0], 0)
        self.assertEqual(t.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 0)
        self.assertEqual(t.s["stage"], 2)
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.row(), held("#1602", WAIT_1602_AT))

    def test_the_same_row_without_the_hold_and_the_waits_stalls_at_2_h(self):        # the control: the sweep and the quiet time are live in this set-up
        t = Row1523()
        stage_since = t.s["stage_since"]
        self.assertEqual(scheduler.run_once(t.con, stage_since + 2 * H - 1, XE)["emitted"], 0)
        res = scheduler.run_once(t.con, stage_since + 2 * H, XE)
        self.assertEqual((res["emitted"], res["accepted"]), (3, 3))
        self.assertEqual(t.scheduler_kinds(), ["DEEP_DIVE", "STALLED", "CHASE"])           # the stage 2 timer at 2 h as well; on the held row it is not sent either
        self.assertEqual(t.row()["work_state"], "stalled")


class ZeroLogs(unittest.TestCase):
    def test_ci_logs_that_say_zero_change_nothing_on_the_held_row(self):
        t = Row1523()
        t.the_box()
        for h in range(1, 73):
            now = HOLD_AT + h * H
            self.assertEqual(scheduler.run_once(t.con, now, XE)["emitted"], 1 if h == 72 else 0, h)      # at 72 h only A21's HOLD_OLD line (asserted below)
            self.assertEqual(scheduler.collect_logs(t.con, now, lambda _: dict(ZERO), XE), {"accepted": 0, "duplicate": 0, "rejected": 0}, h)      # no log is taken of a held row: no build line
            self.assertEqual(t.row(), held("#1602", WAIT_1602_AT), h)
        self.assertEqual(t.scheduler_kinds(), ["HOLD_OLD"])                                 # A21 (Jarvis 26-11 03:28); never STALLED nor STAGE_RETURN
        self.assertEqual(t.s["stage"], 2)                                                  # 3.13: the stop rule does not take a held, waiting row back
        self.assertTrue(t.rebuilt_equal())


class Rebuild(unittest.TestCase):
    def test_a_damaged_work_state_is_put_back_by_the_rebuild(self):                    # the compare can fail, and the events win
        t = Row1523()
        t.the_box()
        for h in (3, 30, 72):
            scheduler.run_once(t.con, HOLD_AT + h * H, XE)
        t.con.execute("UPDATE tickets SET work_state='stalled', hold_by=NULL, hold_since=NULL, waiting_on_target='#1594' WHERE ticket='1523'")
        self.assertFalse(t.rebuilt_equal())
        self.assertEqual(t.row(), held("#1602", WAIT_1602_AT))
        self.assertTrue(t.rebuilt_equal())

    def test_the_rebuild_from_the_events_alone_into_a_fresh_database(self):
        t = Row1523()
        t.the_box()
        for h in range(1, 73):
            scheduler.run_once(t.con, HOLD_AT + h * H, XE)
        fresh = db.migrate(db.connect())
        for r in t.con.execute("SELECT ticket, event, signed_by, order_ref, ts FROM events ORDER BY seq"):
            ledger.submit(fresh, {"ticket": r["ticket"], "event": json.loads(r["event"]), "signed_by": r["signed_by"], "order_ref": r["order_ref"], "ts": r["ts"]}, XE, r["ts"])
        cols = ", ".join(("stage",) + WORK)
        q = f"SELECT {cols} FROM tickets WHERE ticket='1523'"
        self.assertEqual(tuple(fresh.execute(q).fetchone()), tuple(t.con.execute(q).fetchone()))
        self.assertEqual(tuple(fresh.execute(q).fetchone()), (2,) + tuple(held("#1602", WAIT_1602_AT).values()))


if __name__ == "__main__":
    unittest.main()
