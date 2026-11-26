"""Ruling A21 / DECISIONS 57 (Jarvis 26-11 03:28, WO-M21852): "A pin past its expiry (and a hold older than 72 h) stays in force and sends Jarvis one line a day; it never ends by itself."
The line goes to the Head (the role; RULINGS-26-11.md:36 "one line a day to the Head"). One per day per pin / per hold, not per sweep and not per stay. The hold line (HOLD_OLD) has its door and the sweep sends it;
tests/test_scheduler_1_10.py:178 moved with A21 (Jarvis 26-11 03:28): a held row at 100 h owes one HOLD_OLD line and nothing else. Scratch databases only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H, D = 3600, 86400


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


def kinds(con, ticket, kind):
    return [r["ts"] for r in con.execute("SELECT ts FROM events WHERE ticket=? AND json_extract(event, '$.kind')=? ORDER BY seq", (ticket, kind))]


def pinned_row(stage=3, after=2 * H):
    t = XT(stage)
    t.do("Head", {"kind": "PIN", "reason": "freeze", "expires": t.ts + after})
    return t, t.s["pinned"]["expires"]


def held_row(stage=3):
    t = XT(stage)
    t.do("Head", {"kind": "SET_HOLD", "why": "wait for legal", "release_condition": "legal says yes"})
    return t, t.s["held"]["since"]


class APinPastItsExpiry(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        t, self.exp = pinned_row()
        load(self.con, "P", t)

    def test_it_never_ends_by_itself(self):
        for d in range(0, 12):
            scheduler.run_once(self.con, self.exp + d * D + 5 * H, XE)
        self.assertTrue(readapi.ticket(self.con, "P")["pinned"])
        self.assertEqual(readapi.ticket(self.con, "P")["pin"]["reason"], "freeze")

    def test_nothing_before_the_expiry(self):
        scheduler.run_once(self.con, self.exp - 1, XE)
        self.assertEqual(kinds(self.con, "P", "PIN_EXPIRED"), [])

    def test_one_line_a_day_not_one_a_sweep(self):
        for h in (0, 1, 5, 23):                                             # day 0: four sweeps, one line
            scheduler.run_once(self.con, self.exp + h * H, XE)
        self.assertEqual(kinds(self.con, "P", "PIN_EXPIRED"), [self.exp])
        for h in (24, 30, 47, 48, 71):                                      # day 1: 24 to 47, day 2: 48 to 71
            scheduler.run_once(self.con, self.exp + h * H, XE)
        self.assertEqual(kinds(self.con, "P", "PIN_EXPIRED"), [self.exp, self.exp + 24 * H, self.exp + 48 * H])

    def test_the_same_sweep_twice_is_one_line(self):
        scheduler.run_once(self.con, self.exp + H, XE)
        r = scheduler.run_once(self.con, self.exp + H, XE)
        self.assertEqual((len(kinds(self.con, "P", "PIN_EXPIRED")), r["accepted"]), (1, 0))

    def test_the_line_goes_to_the_head_and_says_it_still_holds(self):
        scheduler.run_once(self.con, self.exp + 2 * D + H, XE)
        lines = [x for _, t, x in scheduler.report_lines(self.con, 0, self.exp + 2 * D + H) if t == "P" and "expiry" in x]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("ticket P: Head: the pin is past its expiry"), lines[0])
        self.assertIn("still holds", lines[0])
        self.assertIn("2 d", lines[0])
        self.assertIn(", EXPIRED]", lines[0])                               # the pin text after it, as on every scheduler line

    def test_a_new_pin_starts_its_own_count(self):
        scheduler.run_once(self.con, self.exp + H, XE)
        later = self.exp + 3 * D
        ledger.submit(self.con, {"ticket": "P", "event": {"kind": "PIN", "reason": "again", "expires": later}, "signed_by": "Head", "order_ref": "p2", "ts": self.exp + 2 * H}, XE)
        scheduler.run_once(self.con, self.exp + D + H, XE)                 # the first pin would be at day 1: the new one is not past its expiry
        self.assertEqual(kinds(self.con, "P", "PIN_EXPIRED"), [self.exp + H])
        scheduler.run_once(self.con, later, XE)
        self.assertEqual(kinds(self.con, "P", "PIN_EXPIRED"), [self.exp + H, later])

    def test_unpin_ends_the_lines(self):
        ledger.submit(self.con, {"ticket": "P", "event": {"kind": "UNPIN", "reason": "done"}, "signed_by": "Head", "order_ref": "u", "ts": self.exp + H}, XE)
        scheduler.run_once(self.con, self.exp + 2 * D, XE)
        self.assertEqual(kinds(self.con, "P", "PIN_EXPIRED"), [])

    def test_a_pin_with_no_expiry_sends_nothing(self):
        con = db.migrate(db.connect())
        from bifrost import importer
        importer.import_rows(con, [{"row": 77, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "open issue", "pin": {"stage": 2, "by": "w", "ts": 5, "reason": "kept"}}], "f.json", 1_700_000_000, XE)
        scheduler.run_once(con, 1_700_000_000 + 30 * D, XE)
        self.assertEqual(kinds(con, "77", "PIN_EXPIRED"), [])
        self.assertTrue(readapi.ticket(con, "77")["pinned"])


class AHoldOlderThan72h(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        t, self.since = held_row()
        load(self.con, "HLD", t)

    def test_it_never_ends_by_itself(self):
        for d in range(0, 12):
            scheduler.run_once(self.con, self.since + d * D + H, XE)
        self.assertTrue(readapi.ticket(self.con, "HLD")["held"])


class APinnedHeldRow(unittest.TestCase):
    def test_the_pin_line_goes_on_a_held_row_its_clocks_paused(self):
        con = db.migrate(db.connect())
        t, exp = pinned_row(after=2 * H)
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "r"})
        since = t.s["held"]["since"]
        load(con, "B", t)
        scheduler.run_once(con, since + 80 * H, XE)
        self.assertEqual(len(kinds(con, "B", "PIN_EXPIRED")), 1)
        self.assertEqual([k for k in ("STUCK_ALERT", "STUCK_CHECK", "STALLED") if kinds(con, "B", k)], [])      # the hold still pauses every clock
        self.assertTrue(readapi.ticket(con, "B")["held"])


class TheDoor(unittest.TestCase):
    """The machine asks it again: a line is refused for a row with nothing to say, before its time, twice in a day, or from another signer."""

    def at(self, t, ts):
        t.ts = ts - 60                                                      # XT.do adds 60

    def test_pin_line(self):
        t, exp = pinned_row()
        pts = t.s["pinned"]["ts"]
        self.at(t, exp - 1)
        self.assertIn("not past its expiry", t.refused("Scheduler", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": pts}))
        self.at(t, exp + H)
        self.assertIn("may be signed", t.refused("Head", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": pts}))
        self.assertIn("day", t.refused("Scheduler", {"kind": "PIN_EXPIRED", "day": 1, "pin_ts": pts}))
        self.assertIn("day", t.refused("Scheduler", {"kind": "PIN_EXPIRED", "pin_ts": pts}))
        self.assertIn("another pin", t.refused("Scheduler", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": pts + 1}))
        self.at(t, exp + H)
        t.do("Scheduler", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": pts})
        self.at(t, exp + 2 * H)
        self.assertIn("already", t.refused("Scheduler", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": pts}))
        self.at(t, exp + D)
        t.do("Scheduler", {"kind": "PIN_EXPIRED", "day": 1, "pin_ts": pts})
        self.assertTrue(t.s["pinned"])

    def test_pin_line_on_a_row_with_no_pin(self):
        t = XT(3)
        self.assertIn("not pinned", t.refused("Scheduler", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": 1}))

    def test_hold_line(self):
        t, since = held_row()
        self.at(t, since + 72 * H - 1)
        self.assertIn("72 h", t.refused("Scheduler", {"kind": "HOLD_OLD", "day": 0, "hold_since": since}))
        self.at(t, since + 73 * H)
        self.assertIn("may be signed", t.refused("FDE", {"kind": "HOLD_OLD", "day": 0, "hold_since": since}))
        self.assertIn("day", t.refused("Scheduler", {"kind": "HOLD_OLD", "day": 1, "hold_since": since}))
        self.assertIn("another hold", t.refused("Scheduler", {"kind": "HOLD_OLD", "day": 0, "hold_since": since - 1}))
        self.at(t, since + 73 * H)
        t.do("Scheduler", {"kind": "HOLD_OLD", "day": 0, "hold_since": since})
        self.at(t, since + 90 * H)
        self.assertIn("already", t.refused("Scheduler", {"kind": "HOLD_OLD", "day": 0, "hold_since": since}))
        self.assertTrue(t.s["held"])

    def test_hold_line_on_a_row_not_held(self):
        t = XT(3)
        self.assertIn("not on hold", t.refused("Scheduler", {"kind": "HOLD_OLD", "day": 0, "hold_since": 1}))

    def test_a_stage_move_in_the_day_sends_no_second_line(self):
        """The count is on the pin itself, and the order_ref names the pin and the day, not the stay."""
        t, exp = pinned_row(stage=3)
        pts = t.s["pinned"]["ts"]
        st = t.s
        env = scheduler.due("P", st, exp + H)
        ref = [e["order_ref"] for e in env if e["event"]["kind"] == "PIN_EXPIRED"]
        self.assertEqual(ref, [f"SCHED-P-PIN_EXPIRED-{pts}-day0"])
        self.at(t, exp + H)
        t.do("Scheduler", {"kind": "PIN_EXPIRED", "day": 0, "pin_ts": pts})
        st = dict(t.s, stage=4, stage_since=exp + 2 * H)                   # as if the row had moved on
        self.assertEqual([e for e in scheduler.due("P", st, exp + 3 * H) if e["event"]["kind"] == "PIN_EXPIRED"], [])


class AHoldOlderThan72hSweep(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        t, self.since = held_row()
        load(self.con, "HLD", t)

    def test_nothing_before_72_h_then_one_line_a_day(self):
        for h in (1, 48, 71):
            scheduler.run_once(self.con, self.since + h * H, XE)
        scheduler.run_once(self.con, self.since + 72 * H - 1, XE)
        self.assertEqual(kinds(self.con, "HLD", "HOLD_OLD"), [])
        for h in (72, 80, 95, 96, 119, 121):
            scheduler.run_once(self.con, self.since + h * H, XE)
        self.assertEqual(kinds(self.con, "HLD", "HOLD_OLD"), [self.since + 72 * H, self.since + 96 * H, self.since + 120 * H + H])

    def test_the_line_goes_to_the_head_and_says_it_is_still_held(self):
        now = self.since + 100 * H
        scheduler.run_once(self.con, now, XE)
        lines = [x for _, t, x in scheduler.report_lines(self.con, 0, now) if t == "HLD"]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("ticket HLD: Head: on hold for 100 h"), lines[0])
        self.assertIn("wait for legal", lines[0])
        self.assertIn("still held", lines[0])

    def test_a_new_hold_starts_its_own_count(self):
        scheduler.run_once(self.con, self.since + 73 * H, XE)
        ledger.submit(self.con, {"ticket": "HLD", "event": {"kind": "CLEAR_HOLD", "reason": "legal said yes"}, "signed_by": "Head", "order_ref": "c", "ts": self.since + 74 * H}, XE)
        ledger.submit(self.con, {"ticket": "HLD", "event": {"kind": "SET_HOLD", "why": "again", "release_condition": "x"}, "signed_by": "Head", "order_ref": "h2", "ts": self.since + 75 * H}, XE)
        scheduler.run_once(self.con, self.since + 98 * H, XE)              # the old hold would be at day 1; the new one is 23 h old
        self.assertEqual(kinds(self.con, "HLD", "HOLD_OLD"), [self.since + 73 * H])
        scheduler.run_once(self.con, self.since + 147 * H, XE)
        self.assertEqual(kinds(self.con, "HLD", "HOLD_OLD"), [self.since + 73 * H, self.since + 147 * H])


class TheSweepAsksFirst(unittest.TestCase):
    """The sweep itself owes no line before 72 h and none for a day already told (not only the machine's door): `due` is pure."""

    def test_due_at_the_72_h_boundary_and_once_a_day(self):
        t, since = held_row()
        hold = lambda st, now: [e for e in scheduler.due("HLD", st, now) if e["event"]["kind"] == "HOLD_OLD"]      # noqa: E731
        self.assertEqual(hold(t.s, since + 72 * H - 1), [])
        self.assertEqual([(e["event"]["day"], e["order_ref"]) for e in hold(t.s, since + 72 * H)], [(0, f"SCHED-HLD-HOLD_OLD-{since}-day0")])
        t.ts = since + 73 * H - 60                                          # XT.do adds 60
        t.do("Scheduler", {"kind": "HOLD_OLD", "day": 0, "hold_since": since})
        self.assertEqual(hold(t.s, since + 95 * H), [])                     # day 0 told: nothing more that day
        self.assertEqual([e["event"]["day"] for e in hold(t.s, since + 96 * H)], [1])


class BothOnOneRow(unittest.TestCase):
    def test_a_held_and_pinned_row_gets_both_lines(self):
        con = db.migrate(db.connect())
        t, exp = pinned_row(after=2 * H)
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "r"})
        since = t.s["held"]["since"]
        load(con, "B", t)
        scheduler.run_once(con, since + 80 * H, XE)
        self.assertEqual((len(kinds(con, "B", "PIN_EXPIRED")), len(kinds(con, "B", "HOLD_OLD"))), (1, 1))
        self.assertEqual([k for k in ("STUCK_ALERT", "STUCK_CHECK", "STALLED") if kinds(con, "B", k)], [])      # the hold still pauses every clock


if __name__ == "__main__":
    unittest.main()
