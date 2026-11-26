"""Plan box 9.6 (docs/bifrost-2.0-build-plan-24-11.md:168), the second line of defence: the machine itself refuses STALLED on the row 1523 case.
Lang's tick read on 3c02ec9 (Lang-tick-9.6-3c02ec9-26-11.md, gap G1): the scheduler guard is pinned by test_box_9_6_26_11.py, but the refusal in the machine
(xstate/core.mjs, STALLED: "a held ticket is never stalled" / "a ticket that waits on something is never stalled") is asserted by no test with its words,
and removing it survives the 9.6 file. Here a STALLED envelope made exactly as the sweep makes it (scheduler._env) is sent through ledger.submit (the real write path),
past the 2 h quiet time of stage 2, and the answer is held to the exact words, the rejected table, and the row and events left as they were.
Found on f50e3e0 (first run of this file): a sweep-shaped STALLED (it carries `since`) on a HELD row never reaches core.mjs STALLED; it is refused one step earlier at the
door for scheduler events (xstate/machine.mjs:125-127, D2: "STALLED: the ticket is on hold, its clocks are paused"). The core words "a held ticket is never stalled" are
reached by a STALLED without `since` (the shape from the code before D2, which machine.mjs:125 still takes "as it was"). Both doors are pinned here with their words;
the wait has no D2 door, so the sweep's own shape reaches core.mjs ("a ticket that waits on something is never stalled").
LIMIT: one ticket, scratch in-memory database, the shared XEngine; only the refusal's words and its effects on the row are pinned, not the order of the other checks in STALLED
beyond "held" before "waits" (the 1523 row is both, and reads the hold's words)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger, scheduler  # noqa: E402
from test_box_9_6_26_11 import H, HOLD_AT, WAIT_1602_AT, Row1523, held  # noqa: E402
from xhelpers import XE  # noqa: E402

HELD_WORDS = "a held ticket is never stalled"
HELD_DOOR_WORDS = "STALLED: the ticket is on hold, its clocks are paused"      # machine.mjs:127, the D2 door for scheduler events with `since`
WAIT_WORDS = "a ticket that waits on something is never stalled"


def stalled(t, now, n, since=True):
    """A STALLED envelope as the sweep would make it for this row now (scheduler._env), with its own order_ref; since=False: without `since` (before D2)."""
    env = scheduler._env("1523", t.s, "STALLED", now, hours=(now - t.s["stage_since"]) // H, stage=t.s["stage"])
    env["order_ref"] = f"{env['order_ref']}-9.6b-{n}-{since}"
    if not since:
        del env["event"]["since"]
    return env


def counts(t):
    return (t.con.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            t.con.execute("SELECT COUNT(*) FROM events WHERE json_extract(event,'$.kind')='STALLED'").fetchone()[0])


class TheMachineRefuses(unittest.TestCase):
    def test_the_held_and_waiting_1523_row_is_refused_with_the_holds_words(self):
        t = Row1523()
        t.the_box()
        before = counts(t)
        want = []
        for n, h in enumerate((2, 3, 24, 72), 1):                                         # all past the 2 h quiet time of stage 2 (BUILDER.json stall_after_h)
            for since, words in ((False, HELD_WORDS), (True, HELD_DOOR_WORDS)):         # core.mjs STALLED; the D2 door in machine.mjs
                got = ledger.submit(t.con, stalled(t, HOLD_AT + h * H, n, since), XE, HOLD_AT + h * H)
                self.assertEqual((got["status"], got.get("reason")), ("rejected", words), (h, since))
                self.assertEqual(t.con.execute("SELECT reason FROM rejected WHERE id = ?", (got["rejected_id"],)).fetchone()[0], words, (h, since))
                self.assertEqual(t.row(), held("#1602", WAIT_1602_AT), (h, since))
                want.append(words)
        self.assertEqual(counts(t), before)                                                 # no event written, no STALLED
        self.assertEqual([r[0] for r in t.con.execute("SELECT reason FROM rejected ORDER BY id")], want)
        self.assertTrue(t.rebuilt_equal())

    def test_after_the_hold_is_cleared_the_wait_on_1602_is_refused_with_the_waits_words(self):
        t = Row1523()
        t.the_box()
        cleared = HOLD_AT + 1 * H
        t.send("Head", {"kind": "CLEAR_HOLD", "reason": "the Head lifts the hold, #1602 still awaited"}, cleared)
        self.assertEqual((t.row()["work_state"], t.row()["waiting_on_target"], t.row()["hold_by"]), ("waiting_on", "#1602", None))
        before = counts(t)
        for n, h in enumerate((3, 5, 48), 1):                                              # past the 2 h quiet time, counted from the clear as well
            now = cleared + h * H
            for since in (True, False):
                got = ledger.submit(t.con, stalled(t, now, n, since), XE, now)
                self.assertEqual((got["status"], got.get("reason")), ("rejected", WAIT_WORDS), (h, since))
                self.assertEqual(t.con.execute("SELECT reason FROM rejected WHERE id = ?", (got["rejected_id"],)).fetchone()[0], WAIT_WORDS, (h, since))
                self.assertEqual(t.row()["work_state"], "waiting_on", (h, since))
        self.assertEqual(counts(t), before)
        self.assertTrue(t.rebuilt_equal())

    def test_the_control_the_same_envelope_on_the_row_with_no_hold_and_no_wait_is_accepted(self):      # the refusal comes from the hold or the wait, not the envelope
        for since in (True, False):
            t = Row1523()
            now = t.s["stage_since"] + 2 * H
            got = ledger.submit(t.con, stalled(t, now, 1, since), XE, now)
            self.assertEqual(got["status"], "accepted", (since, got))
            self.assertEqual(t.row()["work_state"], "stalled", since)


if __name__ == "__main__":
    unittest.main()
