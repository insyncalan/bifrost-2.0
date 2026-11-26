"""Plan box 3.9 (docs/bifrost-2.0-build-plan-24-11.md:91), the row 1523 case after the hold: held by the Head 18:08, waits #1594 then #1602 push, no evidence.
What test_box_9_6_26_11.py and test_chase_3_8_3_9.py leave open: (1) the 72 h of hold are off the quiet clock of THIS row, so after the release it stalls at exactly 2 h of
not-held quiet time (68 min before the hold + 52 min after it), not at once; (2) the wait that is still there after the hold is cleared does NOT pause that clock, it only keeps
the row from being stalled or chased; (3) the attempt counter of the chase loop is untouched by the hold and the waits: the first chase after the release is attempt 1.
Built on Row1523 of test_box_9_6_26_11.py (imported, not edited). LIMIT: one ticket, scratch in-memory database; stage 2 is the only stage with a ruled quiet time (2 h)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import scheduler  # noqa: E402
from test_box_9_6_26_11 import HOLD_AT, Row1523  # noqa: E402
from xhelpers import XE  # noqa: E402

H = 3600
M = 60
CLEAR_AT = HOLD_AT + 72 * H                    # the Head clears the hold 72 h after 18:08; the wait on #1602 stays
DUE_AT = CLEAR_AT + 52 * M                     # 17:00 entry -> 18:08 hold is 68 min of quiet; 120 - 68 = 52 min after the clear


def kinds(t, now):
    return [e["event"]["kind"] for e in scheduler.due("1523", t.s, now) if e["event"]["kind"] in ("STALLED", "CHASE")]


def released(wait_cleared_at):
    t = Row1523()
    t.the_box()
    for h in range(1, 73):
        scheduler.run_once(t.con, HOLD_AT + h * H, XE)
    t.send("Head", {"kind": "CLEAR_HOLD", "reason": "#1602 pushed"}, CLEAR_AT)
    if wait_cleared_at is not None:
        t.send("Head", {"kind": "CLEAR_WAITING_ON", "reason": "#1602 pushed"}, wait_cleared_at)
    return t


class AfterTheHold(unittest.TestCase):
    def test_the_hold_is_off_the_quiet_clock_the_row_stalls_at_2_h_of_unheld_quiet(self):
        t = released(CLEAR_AT + 1)
        self.assertEqual(t.s["work_state"], "queued")
        self.assertEqual(kinds(t, DUE_AT - 1), [])                                   # 72 h of hold taken off: not stalled at once
        self.assertEqual(kinds(t, DUE_AT), ["STALLED", "CHASE"])

    def test_the_wait_left_after_the_hold_keeps_it_unchased_but_does_not_pause_the_clock(self):
        t = released(None)
        self.assertEqual(t.s["work_state"], "waiting_on")
        for now in (DUE_AT, DUE_AT + 5 * H):
            self.assertEqual(kinds(t, now), [], now)                                 # waiting: never stalled, never chased
            self.assertEqual(scheduler.build_activity(t.con, now), [("1523", "1523: 2 Building · waiting_on #1602", False)], now)
        t.send("Head", {"kind": "CLEAR_WAITING_ON", "reason": "#1602 pushed"}, DUE_AT + 5 * H)
        self.assertEqual(kinds(t, DUE_AT + 5 * H), ["STALLED", "CHASE"])             # the 5 h of wait were quiet time: due at once

    def test_the_chase_count_is_untouched_by_the_hold_and_the_waits(self):
        t = Row1523()
        before = t.s.get("loops")
        t.the_box()
        for h in range(1, 73):
            scheduler.run_once(t.con, HOLD_AT + h * H, XE)
        self.assertEqual(t.s.get("loops"), before)
        t.send("Head", {"kind": "CLEAR_HOLD", "reason": "#1602 pushed"}, CLEAR_AT)
        t.send("Head", {"kind": "CLEAR_WAITING_ON", "reason": "#1602 pushed"}, CLEAR_AT + 1)
        self.assertEqual(t.s.get("loops"), before)
        res = scheduler.run_once(t.con, DUE_AT, XE)
        self.assertEqual(res["rejected"], 0)
        self.assertEqual(t.scheduler_kinds()[-2:], ["STALLED", "CHASE"])
        self.assertEqual((t.s["work_state"], t.s["loops"]["2"]["attempts"], t.s["loops"]["2"]["escalated"]), ("stalled", {"_": 1}, None))      # attempt 1, not escalated


if __name__ == "__main__":
    unittest.main()
