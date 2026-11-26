"""R9c Q1 (Alan Question 26), pinned on 2c7a5d9. Ruling, the Human 26-11 about 09:22, relayed by Wanda 26-11 09:31 (WO-M22991), verbatim:
"No: only evidence dated ahead; past-dated evidence keeps its own date".
So the R9c clock (Alan 25-11 14:31 item 7: "the sweep that first reads the evidence"; 25-11 12:47: "the next decision 6 h after it") is for evidence dated AHEAD of
(after) that sweep only. Evidence dated in the past but told late (after the sweep that kept the build, or after any sweep) keeps its own date: the 3.12 clock counts
from its date, no EVIDENCE_READ is written for it, and the machine refuses one sent for it.
Probe on 2c7a5d9 (job r9c-q1): the head already keeps the date; these tests pin it. The cases are Lang's skipped
test_lang_r9c_clock_26_11.R9cFirstRead.test_question_dated_in_the_past_told_late (a) and (b), and test_lang_r9c_q2_26_11c.Q1.test_q1_dated_in_the_past_told_late.
Harness: Lang's run() (test_lang_r9c_clock_26_11: a stage-2 row, a moved log at 2 h and a zero log at 5 h, BUILD_STAYS at 6 h; sweeps every `step` h, one push dated
`date` told at `told_at`, before the sweep of that time)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_clocks_r9_r10_25_11 import B, H  # noqa: E402
from test_l6_r9c_b_26_11 import mark, reads  # noqa: E402
from test_lang_r9c_clock_26_11 import MOVED_STAYS, SHOWN, returned_at  # noqa: E402
from xhelpers import XE  # noqa: E402

Q26 = ("R9c Q1, the Human 26-11 ~09:22 (Question 26, relayed by Wanda 09:31, WO-M22991): \"No: only evidence dated ahead; past-dated evidence keeps its own date\"")


def build(step, told_at, date, end=30):
    """Lang's run(), but returns the row too: [(kind, h)] of the logs and decisions, and the B."""
    t = B(*MOVED_STAYS)
    h, told = step, False
    while h <= end + 1e-9:
        if not told and told_at is not None and h >= told_at - 1e-9:
            t.add(("push", date)); told = True
        t.hour(h)
        h = round(h + step, 6)
    return t, t.when(*SHOWN)


class PastDatedKeepsItsOwnDate(unittest.TestCase):
    def check(self, step, told_at, date, own, read_at):
        """own: STAGE_RETURN when the push counts at its own date (the ruling); read_at: the first sweep that reads it (the reading the ruling refuses)."""
        t, got = build(step, told_at, date)
        _, at_sweep = build(step, told_at, read_at)      # the same row with the push dated at the first-reading sweep: the clock the ruling refuses for it
        self.assertEqual(returned_at(got), own, "%s: push dated %s h told at %s h, sweeps every %s h: its own date counts, STAGE_RETURN at %s h; got %r" % (Q26, date, told_at, step, own, got))
        self.assertNotEqual(returned_at(got), returned_at(at_sweep), "%s: not counted at the sweep of %s h (that row returns at %s h)" % (Q26, read_at, returned_at(at_sweep)))
        self.assertEqual(reads(t), [], "%s: no EVIDENCE_READ for evidence dated in the past" % Q26)
        self.assertEqual(t.con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0, "no sweep writes a read the machine refuses (a refusal counts for the breaker)")
        self.assertTrue(t.rebuilt_equal())
        return t

    def test_a_dated_6_5_h_told_at_9_5_h_hourly_sweeps(self):
        """Lang (a): BUILD_STAYS at 6 h, push dated 6.5 h told at 9.5 h, first read at 10 h. Its date: 6.5 + 6 = 12.5, the 13 h sweep returns it. Not 16 h (10 + 6)."""
        self.check(1, 9.5, 6.5, 13.0, 10)

    def test_b_dated_5_5_h_before_the_stay_told_at_6_5_h(self):
        """Lang (b): push dated 5.5 h (before the 6 h stay) told at 6.5 h, first read at 7 h: STAGE_RETURN at 12.0 h, not 13.0 h."""
        self.check(1, 6.5, 5.5, 12.0, 7)

    def test_dated_3_h_told_at_6_5_h(self):
        """The order's example: a push dated 3 h told at 6.5 h, after the 6 h stay. Its date is before both logs of the next pair (7 h, 10 h): STAGE_RETURN at 11 h. At the first-reading
        sweep (7 h) it would keep the row at the next decision (evidence since the first log): later."""
        self.check(1, 6.5, 3, 11.0, 7)

    def test_half_hour_sweeps_dated_6_5_h_told_at_9_5_h(self):
        """Sweeps every 0.5 h: the push dated 6.5 h is told before the 9.5 h sweep, which reads it. Counted at 6.5 h: STAGE_RETURN at 14.0 h; counted at 9.5 h it would be 15.5 h."""
        self.check(0.5, 9.5, 6.5, 14.0, 9.5)

    def test_the_evidence_of_the_rule_keeps_the_date(self):
        """The 3.12 list after the sweep that reads it: the push at 6.5 h is there at 6.5 h (the time of building then), not at the sweep's time."""
        t, _ = build(1, 9.5, 6.5, end=10)
        self.assertIn([t.sec(6.5), 6.5 * H], [list(e) for e in (t.s.get("build_evidence") or [[t.s["evidence_ts"], t.s["evidence_at"]]])], Q26)
        self.assertNotIn(t.sec(10), [e[0] for e in (t.s.get("build_evidence") or [])], Q26)
        n = t.con.execute("SELECT count(*) FROM events").fetchone()[0]
        ledger.rebuild(t.con, XE)
        self.assertEqual(t.con.execute("SELECT count(*) FROM events").fetchone()[0], n)
        self.assertTrue(t.rebuilt_equal())

    def test_the_machine_refuses_a_read_of_past_dated_evidence(self):
        """An EVIDENCE_READ sent by hand at the 10 h sweep for the push dated 6.5 h: refused (nothing dated past the sweep), and the clock stays at the push's date."""
        t, _ = build(1, None, None, end=9)
        t.add(("push", 6.5))                                             # told at 9.5 h, after the 9 h sweep
        out = ledger.submit(t.con, {"ticket": "T", "event": mark(t, 10, 6.5), "signed_by": "Scheduler", "order_ref": "q1-hand", "ts": t.sec(10)}, XE)
        self.assertEqual(out["status"], "rejected", "%s: %r" % (Q26, out))
        self.assertIn("no evidence dated past this sweep", out.get("reason", ""), out)
        self.assertEqual(reads(t), [])
        t.hour(10)                                                       # the 10 h sweep that reads it writes no read either
        self.assertEqual(reads(t), [])
        self.assertIn(t.sec(6.5), [e[0] for e in (t.s.get("build_evidence") or [[t.s["evidence_ts"]]])], Q26)


class OnlyDatedAhead(unittest.TestCase):
    """Controls: evidence dated AHEAD of the sweep that first reads it is counted at that sweep (the R9c clock, Lang's 3 S+6h tests)."""

    def test_dated_1000_h_told_at_9_5_h_counts_at_the_10_h_sweep(self):
        t, got = build(1, 9.5, 1000)
        self.assertEqual(returned_at(got), 16.0, got)
        self.assertEqual(reads(t), [("Scheduler", 10.0, "T", 1000.0, 10.0)])

    def test_dated_at_the_sweep_that_reads_it_is_not_ahead(self):
        """Dated 10 h, told at 9.5 h, read at 10 h: not dated ahead (its date is the sweep): no EVIDENCE_READ, STAGE_RETURN at 16 h as its date gives."""
        t, got = build(1, 9.5, 10)
        self.assertEqual(returned_at(got), 16.0, got)
        self.assertEqual(reads(t), [])


if __name__ == "__main__":
    unittest.main()
