"""Ruling A21 (DECISIONS 57, Jarvis 26-11 03:28): PIN_EXPIRED and HOLD_OLD are the Head's daily lines of a pin past its expiry and of a hold older than 72 h.
Found by a pre-read (agents-26-11/w7-pre, bin/probe_fold.py): core.mjs refused 'the ticket is not pinned' / 'the ticket is not on hold' on FOLD too, so an old log that holds such a line
on a row that was no longer pinned / held (the pin was taken off, the hold cleared, after the line was stored) did not fold and the ticket stopped (R2).
Here: on fold a line with no pin / no hold does nothing (the state is not touched); live it is still refused with the same words. A line on a pinned / held row still keeps its day on fold.
Scratch databases only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.common import Rejected, frozen_at  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

PIN_LINE = {"kind": "PIN_EXPIRED", "scheduler": 1, "day": 0, "pin_ts": 1, "expires": 1}
HOLD_LINE = {"kind": "HOLD_OLD", "scheduler": 1, "day": 0, "hold_since": 1, "hours": 72, "why": "old"}


def saved(t, *events):
    """A ledger file as earlier code left it: the log of `t` submitted, then `events` already in the log (written raw, as an older door took them)."""
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    r = con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    for n, (by, ev) in enumerate(events):
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                    ("T", json.dumps(ev), by, f"old-{n}", r["ts"] + 60 * (n + 1), r["rulesets"], r["to_state"], r["to_state"]))
    return con


def unpinned():
    t = XT(3)
    t.do("Head", {"kind": "PIN", "reason": "freeze", "expires": t.ts + 3600})
    t.do("Head", {"kind": "UNPIN", "reason": "done"})
    return t


def unheld():
    t = XT(3)
    t.do("Head", {"kind": "SET_HOLD", "why": "wait for legal", "release_condition": "legal says yes"})
    t.do("Head", {"kind": "CLEAR_HOLD", "reason": "legal said yes"})
    return t


def but_count(s):
    """The state without version_events: machine.mjs counts every event of the log in the row (version_events), whatever its handler does."""
    return {k: v for k, v in s.items() if k != "version_events"}


class OldLogFolds(unittest.TestCase):
    def check(self, t, *events):
        con = saved(t, *[("Scheduler", e) for e in events])
        ledger.rebuild(con, XE)                                                 # no error, and the ticket is not stopped (R2)
        live, again = ledger.rebuild(con, XE)                                   # rebuilt_equal (as importer.verify): the log folds to the same row again
        (row,) = again
        s = view(json.loads(row["snapshot"]))
        self.assertIsNone(frozen_at(s), row["snapshot"][:300])
        self.assertEqual(live, again, "rebuilt_equal")
        self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0)
        ref = saved(t)                                                          # the same log without the old lines
        ledger.rebuild(ref, XE)
        r = view(json.loads(ref.execute("SELECT snapshot FROM tickets").fetchone()[0]))
        self.assertEqual(but_count(s), but_count(r), "the old lines did nothing to the row")
        self.assertEqual(s["version_events"], r["version_events"] + len(events))
        return s

    def test_pin_expired_on_an_unpinned_row_folds_and_does_nothing(self):
        s = self.check(unpinned(), PIN_LINE)
        self.assertIsNone(s["pinned"])

    def test_hold_old_on_an_unheld_row_folds_and_does_nothing(self):
        s = self.check(unheld(), HOLD_LINE)
        self.assertFalse(s["held"])

    def test_both_lines_in_one_old_log_fold(self):
        t = unpinned()
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "r"})
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "r done"})
        s = self.check(t, PIN_LINE, HOLD_LINE, PIN_LINE)
        self.assertEqual((s["pinned"], bool(s["held"])), (None, False))

    def test_the_engine_on_fold_takes_them_and_leaves_the_state_as_it_was(self):
        for t, ev in ((XT(3), PIN_LINE), (XT(3), HOLD_LINE)):
            with self.subTest(kind=ev["kind"]):
                before = view(t._st)
                after = view(XE.decide(t._st, "Scheduler", dict(ev), t.ts + 60, fold=True))
                self.assertEqual(json.dumps(but_count(after), sort_keys=True), json.dumps(but_count(before), sort_keys=True))
                self.assertEqual(after["version_events"], before["version_events"] + 1)


class LiveStillRefused(unittest.TestCase):
    def test_pin_expired_with_no_pin_is_refused_with_the_same_words(self):
        for t in (XT(3), unpinned()):
            self.assertEqual(t.refused("Scheduler", dict(PIN_LINE)), "the ticket is not pinned")

    def test_hold_old_with_no_hold_is_refused_with_the_same_words(self):
        for t in (XT(3), unheld()):
            self.assertEqual(t.refused("Scheduler", dict(HOLD_LINE)), "the ticket is not on hold")

    def test_at_the_door_of_the_ledger_too(self):
        con = saved(unpinned())
        for n, (ev, why) in enumerate(((PIN_LINE, "the ticket is not pinned"), (HOLD_LINE, "the ticket is not on hold"))):
            r = ledger.submit(con, {"ticket": "T", "event": dict(ev), "signed_by": "Scheduler", "order_ref": f"new-{n}", "ts": 1_700_900_000 + n}, XE)
            self.assertEqual((r["status"], r.get("reason")), ("rejected", why))

    def test_engine_live_refuses(self):
        for ev, why in ((PIN_LINE, "the ticket is not pinned"), (HOLD_LINE, "the ticket is not on hold")):
            t = XT(3)
            with self.assertRaises(Rejected) as r:
                XE.decide(t._st, "Scheduler", dict(ev), t.ts + 60)
            self.assertEqual(r.exception.reason, why)


class PinnedOrHeldStillKeepTheDay(unittest.TestCase):
    """The fold of a line on a row that IS pinned / held is unchanged: it keeps the day told."""
    def test_pin(self):
        t = XT(3)
        t.do("Head", {"kind": "PIN", "reason": "freeze", "expires": t.ts + 3600})
        after = view(XE.decide(t._st, "Scheduler", dict(PIN_LINE, day=4), t.ts + 600, fold=True))
        self.assertEqual(after["pinned"]["told_day"], 4)

    def test_hold(self):
        t = XT(3)
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "r"})
        after = view(XE.decide(t._st, "Scheduler", dict(HOLD_LINE, day=2), t.ts + 600, fold=True))
        self.assertEqual(after["held"]["told_day"], 2)


if __name__ == "__main__":
    unittest.main()
