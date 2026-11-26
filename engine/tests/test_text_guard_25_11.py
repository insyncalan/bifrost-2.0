"""25-11 13:18, Jarvis (M21090 no. 3): plan boxes 4.4, 1.12 and X.12 (found by run, PLAN-MAP-1300 3 and 4): the words of PIN (reason), SET_HOLD (why, release_condition), CLEAR_HOLD and
CLEAR_WAITING_ON (reason), SET_WAITING_ON (target) and ACTIVITY (what) are text with a letter or a digit. At the door only: an event already in the log folds as it did. A refused ACTIVITY ends no stall.
READING: a character that shows nothing (Unicode Default_Ignorable: the Hangul fillers, which are letters by their class) is no letter; a letter or digit of any script is one; text with one and other
characters besides is taken and kept as it came.
NOT part of it: who may clear a wait. Not named in the order, so not asked: set_by of a wait, `by` of a pin, the reasons of HOLD, RESUME and UNPIN."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import XE  # noqa: E402

H = 3600
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}
WAIT = {"kind": "SET_WAITING_ON", "target": "#1602", "since": 1, "set_by": "Head"}
PIN = {"kind": "PIN", "reason": "r", "expires": 4_000_000_000}
# (what the row has first, the event, its field)
FIELDS = [([], PIN, "reason"), ([], HOLD, "why"), ([], HOLD, "release_condition"), ([HOLD], {"kind": "CLEAR_HOLD", "reason": "r"}, "reason"), ([], WAIT, "target"),
          ([WAIT], {"kind": "CLEAR_WAITING_ON", "reason": "r"}, "reason"), ([], {"kind": "ACTIVITY", "what": "a push"}, "what")]
NOT_TEXT = [{}, {"a": 1}, [], ["x"], 0, 5, 1.5, True, False]
EMPTY = ["", "  ", "\n\t", " ", "​", "​⁠﻿", "­", "ㅤ", "ᅟᅠ ﾠ", ".", "- ?!", "#", "\U0001f600"]
WORDS = ["a", "5", "0", "é", "٣", "א", "日本", "½", "#1602", " x ", "​x​", "ㅤx", "[]5", "\U0001d504"]


def row(first=()):
    t = L(2)
    for ev in first:
        assert t.do("Head", dict(ev)) is None, ev
    return t


def saved(first, *events):
    """The ledger as earlier code left it: `events` are in its log."""
    t = row(first)
    r = t.con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    for n, (by, ev) in enumerate(events, 1):
        t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                      ("T", json.dumps(ev), by, f"old-{n}", t.ts + 60 * n, r["rulesets"], r["to_state"], r["to_state"]))
    ledger.rebuild(t.con, XE)
    t.ts += 60 * len(events)
    return t


class AtTheDoor(unittest.TestCase):
    def test_what_is_no_text_or_says_nothing_is_refused_by_the_name_of_the_field_and_kept_in_rejected(self):
        for first, ev, f in FIELDS:
            t = row(first)
            was, n = [tuple(r) for r in t.con.execute("SELECT * FROM tickets")], t.con.execute("SELECT count(*) FROM events").fetchone()[0]
            for v in NOT_TEXT + EMPTY:
                with self.subTest(kind=ev["kind"], field=f, value=ascii(v)):
                    self.assertIn(f"{ev['kind']}: {f} must be text", t.do("Head", dict(ev, **{f: v})) or "ACCEPTED")
            self.assertEqual([tuple(r) for r in t.con.execute("SELECT * FROM tickets")], was, ev)
            self.assertEqual((t.con.execute("SELECT count(*) FROM events").fetchone()[0], t.con.execute("SELECT count(*) FROM rejected").fetchone()[0]), (n, len(NOT_TEXT + EMPTY)), ev)

    def test_a_field_that_is_not_there_is_refused_as_before(self):
        for first, ev, f in FIELDS:
            for e in ({k: v for k, v in ev.items() if k != f}, dict(ev, **{f: None})):
                self.assertIn(f"{ev['kind']} is missing {f}", row(first).do("Head", e) or "ACCEPTED")

    def test_every_word_is_taken_and_kept_as_it_came(self):
        for first, ev, f in FIELDS:
            for v in WORDS:
                with self.subTest(kind=ev["kind"], field=f, value=ascii(v)):
                    t = row(first)
                    self.assertIsNone(t.do("Head", dict(ev, **{f: v})))
                    s = t.s
                    if not ev["kind"].startswith("CLEAR") and ev["kind"] != "ACTIVITY":
                        self.assertEqual({"PIN": s["pinned"], "SET_HOLD": s["held"], "SET_WAITING_ON": s["waiting_on"]}[ev["kind"]][f], v)
                    self.assertEqual((s["held"], s["waiting_on"]) == (None, None), ev["kind"] not in ("SET_HOLD", "SET_WAITING_ON"))
            self.assertTrue(t.rebuilt_equal(), ev)

    def test_the_refusal_says_what_was_given_in_at_most_40_characters(self):
        self.assertIn("not {}", row().do("Head", dict(PIN, reason={})))
        self.assertLess(len(row().do("Head", dict(PIN, reason=["x" * 5000]))), 120)

    def test_what_the_row_says_first_is_said_first(self):
        self.assertIn("not on hold", row().do("Head", {"kind": "CLEAR_HOLD", "reason": {}}))
        self.assertIn("not waiting", row().do("Head", {"kind": "CLEAR_WAITING_ON", "reason": {}}))


class TheStall(unittest.TestCase):
    def test_a_refused_activity_ends_no_stall_and_is_no_evidence(self):
        t = row()
        t.ts += 3 * H
        self.assertIsNone(t.do("Scheduler", {"kind": "STALLED"}))
        was = t.s
        self.assertEqual(was["work_state"], "stalled")
        for by in ("FDE", "CI", "Head"):
            for v in NOT_TEXT + EMPTY:
                self.assertIsNotNone(t.do(by, {"kind": "ACTIVITY", "what": v}), (by, v))
        self.assertEqual(t.s, was)
        self.assertIsNone(t.do("CI", {"kind": "ACTIVITY", "what": "a push"}))
        self.assertEqual((t.s["work_state"], t.s["evidence_ts"]), ("active", t.ts))
        self.assertTrue(t.rebuilt_equal())

    def test_a_refused_clear_leaves_the_hold_and_the_wait(self):
        for first, kind, f in ((HOLD, "CLEAR_HOLD", "held"), (WAIT, "CLEAR_WAITING_ON", "waiting_on")):
            t = row([first])
            for v in NOT_TEXT + EMPTY:
                t.do("Head", {"kind": kind, "reason": v})
            self.assertIsNotNone(t.s[f], kind)


class InTheLog(unittest.TestCase):
    def test_each_folds_as_it_did_and_the_live_row_is_the_rebuilt_one(self):
        for first, ev, f in FIELDS:
            for v in NOT_TEXT + EMPTY:
                with self.subTest(kind=ev["kind"], field=f, value=ascii(v)):
                    t = saved(first, ("Head", dict(ev, **{f: v})))
                    s = t.s
                    self.assertEqual(json.loads(t.con.execute("SELECT snapshot FROM tickets").fetchone()[0])["status"], "active")
                    if ev["kind"] == "PIN":
                        self.assertEqual(s["pinned"]["reason"], v)
                    elif ev["kind"] in ("SET_HOLD", "SET_WAITING_ON"):
                        self.assertEqual((s["held"] or s["waiting_on"])[f], in_words(v))
                    elif ev["kind"] == "ACTIVITY":
                        self.assertEqual((s["work_state"], s["evidence_ts"]), ("active", t.ts))
                    else:
                        self.assertEqual((s["held"], s["waiting_on"]), (None, None))
                    self.assertTrue(t.rebuilt_equal())

    def test_an_event_cannot_claim_to_be_in_the_log(self):
        for mark in ("_fold", "fold", "replay"):
            for first, ev, f in FIELDS:
                self.assertIsNotNone(row(first).do("Head", dict(ev, **{f: {}, mark: True})), (mark, ev))

    def test_an_old_activity_still_ends_the_stall_it_ended(self):
        t = saved((), ("Scheduler", {"kind": "STALLED"}), ("FDE", {"kind": "ACTIVITY", "what": {}}))
        self.assertEqual((t.s["work_state"], t.s["stalled"]), ("active", False))

    def test_an_old_activity_that_is_no_text_is_still_no_push(self):                            # (asked at the door until 25-11 13:18: test_push_told_25_11 test_no_push)
        for what, by in ((["a push"], None), ("a push", ["fde-9"])):
            self.assertEqual(saved((), ("FDE", {"kind": "ACTIVITY", "what": what})).s.get("pushers"), by, what)


def in_words(v):
    """What String(v) is in the machine, for the values of these lists."""
    if isinstance(v, bool):
        return str(v).lower()
    return "[object Object]" if isinstance(v, dict) else ",".join(v) if isinstance(v, list) else v if isinstance(v, str) else f"{v:g}"


if __name__ == "__main__":
    unittest.main()
