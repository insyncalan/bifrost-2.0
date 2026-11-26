"""R9c clock (Lang, job tr9c, 26-11, on 6b2bbf9). Ruling: Alan 25-11 14:31 item 7 (alan-answers-14-31-25-11.md, relayed by Wanda WO-M21172), RULED:
"R9c clock = the sweep that first reads the evidence". R9c itself (Alan 25-11 12:47, FINAL): evidence dated past the sweep is counted at the SWEEP's
time, "the next decision 6 h after it".

So, for evidence dated after the sweep that first reads it: the clock is S, the time of the first sweep that runs after the evidence is in the
ledger, and the stop (STAGE_RETURN) is due at S + 6 h, when the logs after it are zero. That row must decide exactly as the same row whose push is
dated S (no evidence dated ahead at all, so R9c is not in play there): that run is the second oracle of each test.

Found by the skeptic, B4 (leads/Lang-W1-skeptic-d3b871ea-26-11.md): the head counts it at the sweep that KEPT the build (core.mjs:441
lastBuildEvidence, :660-661 BUILD_STAYS; scheduler.py:58-61 build_evidence), so evidence told after a BUILD_STAYS gets its clock from the NEXT
BUILD_STAYS. Expected RED on 6b2bbf9: R9cFirstRead.test_dated_ahead_told_after_the_stay_*, test_two_sweeps_*, test_told_late_*.
Controls (green on 6b2bbf9, the two readings agree): told before the stay sweep; dated exactly at the sweep that reads it.
QUESTION FOR THE HEAD (skipped, the words do not decide): evidence dated BEFORE the sweep that first reads it but after the sweep that kept the
build; a sweep at which the row is held or the sweeps are paused.

Harness: test_clocks_r9_r10_25_11.B (in build/tests): a stage-2 row, `hour(h)` = one sweep as it runs (run_once, then collect_logs with zero logs).
The order of the calls is the order things are told; the ts of a push is its date. Run from build/: python3 -m unittest tests.test_lang_r9c_clock_26_11
(copy this file into build/tests first)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_clocks_r9_r10_25_11 import B, DECIDED  # noqa: E402

SHOWN = ("BUILD_LOG", *DECIDED, "BUILD_NOT_CHECKED")
MOVED_STAYS = (("moved", 2), ("log", 5))      # a moved log at 2 h, a zero log at 5 h: the 6 h sweep keeps the build (BUILD_STAYS at 6)
ZERO_LOGS = (("log", 2), ("log", 5))


def run(step, told_at, date, start=MOVED_STAYS, end=30):
    """Sweeps every `step` hours from `step` to `end`; one push dated `date` is told at `told_at` (before the sweep of that time, if there is one).
    Returns the timeline [(kind, hour)] of the logs and the decisions."""
    t = B(*start)
    h, told = step, False
    while h <= end + 1e-9:
        if not told and told_at is not None and h >= told_at - 1e-9:
            t.add(("push", date)); told = True
        t.hour(h)
        h = round(h + step, 6)
    return t.when(*SHOWN)


def returned_at(timeline):
    got = [h for k, h in timeline if k == "STAGE_RETURN"]
    return got[0] if got else None


class R9cFirstRead(unittest.TestCase):
    def check(self, step, told_at, date, clock, start=MOVED_STAYS):
        got = run(step, told_at, date, start)
        self.assertEqual(returned_at(got), clock + 6,
                         "R9c (Alan 14:31: the clock = the sweep that first reads the evidence; 12:47: the next decision 6 h after it): push dated %s h told at %s h, "
                         "sweeps every %s h, first read at %s h: STAGE_RETURN at %s h; got %r" % (date, told_at, step, clock, clock + 6, got))
        self.assertEqual(got, run(step, told_at, clock, start),
                         "counted at the sweep of %s h, the row decides as the one whose push is dated %s h" % (clock, clock))

    def test_dated_ahead_told_after_the_stay_counts_at_the_next_half_hour_sweep(self):
        """Sweeps every 0.5 h; BUILD_STAYS at 6 h (a moved log). Then a push told at 6.5 h, dated 1000 h (and dated 6.75 h: still after the sweep that
        reads it). The first sweep that reads it is 6.5 h, so the clock is 6.5 h and STAGE_RETURN is at 12.5 h (6.5 + 6), as for a push dated 6.5 h.
        6b2bbf9 (B4 probe): dated 1000 h -> BUILD_STAYS at 10.0 h and STAGE_RETURN at 16.0 h (clock = the next BUILD_STAYS)."""
        for date in (1000, 6.75):
            with self.subTest(date=date):
                self.check(0.5, 6.5, date, 6.5)

    def test_two_sweeps_the_first_does_not_read_it(self):
        """Sweeps every 1 h. The 6 h sweep keeps the build and runs BEFORE the push is told (it cannot read it); the push is told at 6.5 h, dated 1000 h.
        The first sweep that reads it is the 7 h one: clock 7 h, STAGE_RETURN at 13.0 h (7 + 6), as for a push dated 7 h. Not 12.0 (the 6 h sweep did not
        read it). 6b2bbf9: BUILD_STAYS at 11.0 h and STAGE_RETURN at 17.0 h (probe, job tr9c)."""
        self.check(1, 6.5, 1000, 7)

    def test_told_late_dated_ahead_counts_at_the_first_sweep_after_it_is_told(self):
        """Sweeps every 1 h; BUILD_STAYS at 6 h. The push dated 1000 h is told late, at 9.5 h (the sweeps of 7, 8 and 9 h ran before it was told). The first
        sweep that reads it is 10 h: clock 10 h, STAGE_RETURN at 16.0 h (10 + 6), as for a push dated 10 h (that row stays at 11 h: evidence since the first
        log of the pair). 6b2bbf9: BUILD_STAYS at 11.0 h and STAGE_RETURN at 17.0 h (clock = the 11 h BUILD_STAYS)."""
        self.check(1, 9.5, 1000, 10)

    def test_control_dated_ahead_told_before_the_stay_sweep(self):
        """Control, the case of R9cClock and K13: zero logs at 2 and 5 h, push dated 1000 h told before the 6 h sweep, sweeps every 1 h. The first sweep that
        reads it is the 6 h one, which also keeps the build: clock 6 h, STAGE_RETURN at 12.0 h. The two readings agree: green on 6b2bbf9."""
        self.check(1, 5.5, 1000, 6, start=ZERO_LOGS)

    def test_control_dated_at_the_sweep_that_reads_it(self):
        """Control (B4 probe, first line): sweeps every 0.5 h, BUILD_STAYS at 6 h, push told at 6.5 h and dated 6.5 h: not dated ahead, its date is the sweep
        that first reads it: STAGE_RETURN at 12.5 h. Green on 6b2bbf9."""
        got = run(0.5, 6.5, 6.5)
        self.assertEqual(returned_at(got), 12.5, got)

    @unittest.skip("QUESTION FOR THE HEAD: evidence dated BEFORE the sweep that first reads it (told late) but after the sweep that kept the build: does the R9c "
                   "clock (the first-reading sweep) apply, or only to evidence dated past that sweep (then its own date counts)? Alan 14:31 item 7 gives the clock "
                   "of R9c, and R9c (12:47) is about evidence dated past the sweep; the words do not say which sweep 'past' is measured from.")
    def test_question_dated_in_the_past_told_late(self):
        """Sweeps every 1 h, BUILD_STAYS at 6 h. (a) push dated 6.5 h, told at 9.5 h: first read at 10 h. Clock = its date: STAGE_RETURN at 13.0 h (6b2bbf9, probe
        tr9c). Clock = the first-reading sweep: as a push dated 10 h, STAGE_RETURN at 16.0 h. (b) push dated 5.5 h (before the stay), told at 6.5 h: 6b2bbf9
        returns at 12.0 h; first-reading sweep 7 h would give 13.0 h. Not asserted."""

    @unittest.skip("QUESTION FOR THE HEAD: does a sweep that runs while the row is held, waiting, or while the sweeps are paused (SWEEP_PAUSED) 'read' the "
                   "evidence, and so start the R9c clock, or is the first reading sweep the first one that may decide the row? The words do not decide it.")
    def test_question_a_sweep_that_cannot_decide_the_row(self):
        """Not asserted, not probed."""


if __name__ == "__main__":
    unittest.main()
