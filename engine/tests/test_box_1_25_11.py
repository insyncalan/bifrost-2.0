"""Box 1 (25-11): the stop and log clocks of bifrost/scheduler.py: counted_logs, stop_verdict, log_due, on hand-built states (no ledger).
Every boundary is tested at the second: exactly on it, one second before, one second after. sh = (2, 5, 6) as in BUILDER.json stage_hours[2]."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import scheduler as S  # noqa: E402

H = 3600
S0 = 1_000_000
SH = (2, 5, 6)
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0}


def lg(h, n=None, **over):
    """A taken zero log at `h` hours of building (ts and at agree)."""
    d = dict(ZERO, kind="BUILD_LOG", taken=True, ts=S0 + round(h * H), at=round(h * H))
    if n is not None:
        d["n"] = n
    d.update(over)
    return d


def st(logs=(), **kw):
    d = {"stage": 2, "stage_since": S0, "flags": {}, "build_logs": logs if isinstance(logs, dict) else list(logs), "builder": "Wanda"}
    d.update(kw)
    return d


def now_h(h):
    return S0 + round(h * H)


class Counted(unittest.TestCase):
    def ts(self, state):
        return [l["ts"] for l in S.counted_logs(state)]

    def test_filters(self):
        a = lg(2)
        for bad in ({"taken": False}, {"unknown": True}, {"held": True}, {"waiting": True}):
            self.assertEqual(S.counted_logs(st([lg(2, **bad)])), [], bad)
        self.assertEqual(S.counted_logs(st([a])), [a])
        self.assertEqual(S.counted_logs(st([{"ts": S0 + 1}])), [])                      # taken missing

    def test_base_is_stage_since_included_and_a_second_earlier_out(self):
        self.assertEqual(self.ts(st([lg(0)])), [S0])
        self.assertEqual(self.ts(st([dict(lg(0), ts=S0 - 1)])), [])
        self.assertEqual(self.ts(st([dict(lg(0), ts=S0 + 1)])), [S0 + 1])

    def test_base_is_the_clear_of_a_wait_when_there_is(self):
        w = {"ts": S0 + 3 * H, "at": 3 * H}
        self.assertEqual(self.ts(st([dict(lg(3), ts=S0 + 3 * H - 1), dict(lg(3), ts=S0 + 3 * H), dict(lg(3), ts=S0 + 3 * H + 1)], wait_cleared=w)), [S0 + 3 * H, S0 + 3 * H + 1])
        self.assertEqual(self.ts(st([dict(lg(1), ts=S0 + 1)], wait_cleared=w)), [])      # stage_since is NOT the base when a wait cleared
        self.assertEqual(self.ts(st([dict(lg(4), ts=S0 + 100)], wait_cleared={"at": 3 * H})), [S0 + 100])      # a clear without ts falls back to stage_since

    def test_stayed_excludes_equal_and_before_includes_a_second_after(self):
        for dt, want in ((-1, False), (0, False), (1, True)):
            got = S.counted_logs(st([dict(lg(2), ts=S0 + 2 * H + dt)], build_stayed=S0 + 2 * H))
            self.assertEqual(bool(got), want, dt)
        self.assertEqual(len(S.counted_logs(st([lg(2)], build_stayed=None))), 1)

    def test_logs_as_a_dict_are_read_by_values(self):
        self.assertEqual(self.ts(st({"a": lg(2), "b": lg(5)})), [S0 + 2 * H, S0 + 5 * H])


class Exempt(unittest.TestCase):
    def test_not_stage_2_held_or_waiting(self):
        base = [lg(2), lg(5)]
        self.assertEqual(S.stop_verdict(st(base), now_h(6), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(st(base, stage=3), now_h(6), SH), ("early", "only a build in Building is stopped"))
        self.assertEqual(S.stop_verdict(st(base, stage=1), now_h(6), SH), ("early", "only a build in Building is stopped"))
        self.assertEqual(S.stop_verdict(st(base, held={"by": "x"}), now_h(6), SH), ("exempt", "a held or waiting row is never stopped"))
        self.assertEqual(S.stop_verdict(st(base, waiting_on={"target": "x"}), now_h(6), SH), ("exempt", "a held or waiting row is never stopped"))


class Early(unittest.TestCase):
    def test_six_hours_exactly_and_a_second_before(self):
        base = [lg(2), lg(5)]
        v, why = S.stop_verdict(st(base), now_h(6) - 1, SH)
        self.assertEqual((v, why), ("early", "the decision is at 6 h of building"))
        self.assertEqual(S.stop_verdict(st(base), now_h(6), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(st(base), now_h(6) + 1, SH)[0], "stop")

    def test_early_wins_over_no_logs(self):
        self.assertEqual(S.stop_verdict(st(), now_h(6) - 1, SH)[0], "early")

    def test_the_clock_is_the_hours_since_the_clear_of_a_wait(self):
        w = {"ts": S0 + 1 * H, "at": 1 * H}
        base = [lg(2), lg(5)]
        self.assertEqual(S.stop_verdict(st(base, wait_cleared=w), now_h(7) - 1, SH)[0], "early")
        self.assertEqual(S.stop_verdict(st(base, wait_cleared=w), now_h(7), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(st(base, wait_cleared={"ts": S0 + H}), now_h(6), SH)[0], "stop")      # no 'at': 0

    def test_time_on_hold_is_not_building(self):
        base = [lg(2), lg(5)]
        s = st(base, flags={"paused_in_stage": H})
        self.assertEqual(S.stop_verdict(s, now_h(7) - 1, SH)[0], "early")
        self.assertEqual(S.stop_verdict(s, now_h(7), SH)[0], "stop")


class Pair(unittest.TestCase):
    def test_no_log_one_log(self):
        self.assertEqual(S.stop_verdict(st(), now_h(6), SH), ("not checked", "log 1 is missing"))
        self.assertEqual(S.stop_verdict(st([lg(2)]), now_h(6), SH), ("not checked", "log 2 is missing"))
        self.assertEqual(S.stop_verdict(st([lg(2, taken=False), lg(5, unknown=True)]), now_h(6), SH), ("not checked", "log 1 is missing"))

    def test_gap_is_sh1_minus_sh0_hours_exactly(self):
        a = lg(2)
        self.assertEqual(S.stop_verdict(st([a, lg(5) | {"at": 5 * H - 1}]), now_h(6), SH), ("not checked", "the logs are less than 3 h apart"))
        self.assertEqual(S.stop_verdict(st([a, lg(5)]), now_h(6), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(st([a, lg(5) | {"at": 5 * H + 1}]), now_h(6), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(st([a, lg(3.9)]), now_h(6), SH)[0], "not checked")
        # another ruling: sh = (1, 5, 6) -> gap 4 h
        self.assertEqual(S.stop_verdict(st([lg(1), lg(5) | {"at": 5 * H - 1}]), now_h(6), (1, 5, 6))[0], "not checked")
        self.assertEqual(S.stop_verdict(st([lg(1), lg(5)]), now_h(6), (1, 5, 6))[0], "stop")

    def test_gap_is_first_to_last_not_the_middle(self):
        s = st([lg(2), lg(3), lg(5.5)])
        self.assertEqual(S.stop_verdict(s, now_h(6), SH)[0], "stop")
        s = st([lg(2), lg(3.5), lg(4)])                                                  # last - first = 2 h < 3 h
        self.assertEqual(S.stop_verdict(s, now_h(6), SH)[0], "not checked")

    def test_gap_comes_before_movement(self):
        self.assertEqual(S.stop_verdict(st([lg(2, tests_run=1), lg(4, tests_run=1)]), now_h(6), SH)[0], "not checked")


class Stays(unittest.TestCase):
    def test_movement_in_any_of_the_counted_logs(self):
        for m in ({"tests_run": 1}, {"commits_since_last": 1}, {"lines_added": 1}, {"lines_removed": 1}, {"pr_number": 5}):
            for i in (0, 1, 2):
                logs = [lg(2), lg(3), lg(5.5)]
                logs[i] = dict(logs[i], **m)
                self.assertEqual(S.stop_verdict(st(logs), now_h(6), SH), ("stays", "a log shows movement"), (m, i))

    def test_evidence_at_the_first_log_stays_a_second_before_does_not(self):
        c0 = S0 + 2 * H
        for ev, want in ((c0 + 1, "stays"), (c0, "stays"), (c0 - 1, "stop"), (None, "stop")):
            self.assertEqual(S.stop_verdict(st([lg(2), lg(5)], evidence_ts=ev), now_h(6), SH)[0], want, ev)
        self.assertEqual(S.stop_verdict(st([lg(2), lg(5)], evidence_ts=S0 + 5 * H), now_h(6), SH), ("stays", "evidence since the first log"))
        self.assertEqual(S.stop_verdict(st([lg(2, tests_run=1), lg(5)], evidence_ts=S0 + 5 * H), now_h(6), SH)[1], "a log shows movement")      # movement is said first

    def test_evidence_number_after_the_second_log(self):
        two = [lg(2, n=4), lg(5, n=7)]
        for en, want in ((6, "stop"), (7, "stop"), (8, "stays"), (99, "stays")):
            v = S.stop_verdict(st(two, evidence_n=en), now_h(6), SH)
            self.assertEqual(v[0], want, en)
            if want == "stays":
                self.assertEqual(v[1], "evidence recorded after the second log")
        self.assertEqual(S.stop_verdict(st(two, evidence_n="9"), now_h(6), SH)[0], "stop")           # not an int: not asked
        self.assertEqual(S.stop_verdict(st([lg(2, n=4), lg(5)], evidence_n=99), now_h(6), SH)[0], "stop")      # the second log has no n
        self.assertEqual(S.stop_verdict(st(two), now_h(6), SH)[0], "stop")

    def test_the_second_log_n_is_the_one_compared_with_two_logs(self):
        self.assertEqual(S.stop_verdict(st([lg(2, n=9), lg(5, n=3)], evidence_n=5), now_h(6), SH)[0], "stays")
        self.assertEqual(S.stop_verdict(st([lg(2, n=1), lg(5, n=9)], evidence_n=5), now_h(6), SH)[0], "stop")


class StayedEarly(unittest.TestCase):
    """A row that has stayed once: six more hours of building since the last evidence (S2)."""
    def s(self, **kw):
        return st([lg(2), lg(5)], build_stayed=S0 + 1 * H, evidence_ts=S0 + 1 * H, evidence_at=1 * H, **kw)

    def test_six_hours_since_the_evidence_exactly(self):
        self.assertEqual(S.stop_verdict(self.s(), now_h(7) - 1, SH), ("early", "less than 6 h since the last evidence"))
        self.assertEqual(S.stop_verdict(self.s(), now_h(7), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(self.s(), now_h(7) + 1, SH)[0], "stop")

    def test_without_evidence_at_it_is_zero(self):
        s = st([lg(2), lg(5)], build_stayed=S0 + 1 * H, evidence_ts=S0 + 1 * H)
        self.assertEqual(S.stop_verdict(s, now_h(6), SH)[0], "stop")
        self.assertEqual(S.stop_verdict(s, now_h(7), SH)[0], "stop")

    def test_needs_stayed_and_evidence_both(self):
        self.assertEqual(S.stop_verdict(st([lg(2), lg(5)], build_stayed=S0 + H, evidence_at=H), now_h(6), SH)[0], "stop")      # no evidence_ts
        self.assertEqual(S.stop_verdict(st([lg(2), lg(5)], evidence_ts=S0 + H, evidence_at=H), now_h(6), SH)[0], "stop")       # not stayed
        self.assertEqual(S.stop_verdict(st([lg(2), lg(5)], build_stayed=0, evidence_ts=S0 + H, evidence_at=H), now_h(6), SH)[0], "stop")


class Kept(unittest.TestCase):
    def v(self, **kw):
        return S.stop_verdict(st([lg(2), lg(5)], **kw), now_h(6), SH)

    def test_each_reason(self):
        self.assertEqual(self.v()[0], "stop")
        self.assertEqual(self.v(legacy=True, builder=None), ("kept", ["imported, no builder"]))
        self.assertEqual(self.v(legacy=True), ("stop", self.v()[1]))                      # imported WITH a builder is not a reason
        self.assertEqual(self.v(pinned=True), ("kept", ["pinned and stuck"]))
        self.assertEqual(self.v(pr={"state": "open"}), ("kept", []))
        self.assertEqual(self.v(pr={"state": "merged"})[0], "stop")
        self.assertEqual(self.v(pr={})[0], "stop")
        self.assertEqual(self.v(builder=None), ("kept", []))
        self.assertEqual(self.v(builder=""), ("kept", []))
        self.assertEqual(self.v(legacy=True, builder=None, pinned=True), ("kept", ["imported, no builder", "pinned and stuck"]))

    def test_sent_back_in_24_h_exactly(self):
        for dt, want in ((-1, "stop"), (0, "stop"), (1, "kept")):
            r = {"ts": now_h(6) - 24 * H + dt}
            v = self.v(stage_return=r)
            self.assertEqual(v[0], want, dt)
        self.assertEqual(self.v(stage_return={"ts": now_h(6) - 24 * H + 1}), ("kept", ["sent back once in 24 h already: for the Head"]))
        self.assertEqual(self.v(stage_return={"ts": now_h(6) - 1})[0], "kept")
        self.assertEqual(self.v(stage_return={"ts": 0})[0], "stop")
        self.assertEqual(self.v(stage_return=None)[0], "stop")

    def test_again_is_a_parameter(self):
        s = st([lg(2), lg(5)], stage_return={"ts": now_h(6) - 10 * H})
        self.assertEqual(S.stop_verdict(s, now_h(6), SH, 10)[0], "stop")
        self.assertEqual(S.stop_verdict(s, now_h(6), SH, 11), ("kept", ["sent back once in 11 h already: for the Head"]))
        self.assertEqual(S.stop_verdict(s, now_h(6), SH)[0], "kept")                      # default 24

    def test_a_reason_wins_over_the_return(self):
        self.assertEqual(self.v(pinned=True, stage_return={"ts": now_h(6) - 1})[1], ["pinned and stuck"])


class Stop(unittest.TestCase):
    def test_the_line(self):
        s = st([lg(2.5), lg(5.9)])
        v, why = S.stop_verdict(s, now_h(7), SH)
        self.assertEqual(v, "stop")
        self.assertEqual(why, f"no activity in both build logs, taken at 2 h and 5 h of building (the two logs: {S0 + 9000}, {S0 + 21240})")

    def test_the_last_counted_log_is_the_second(self):
        v, why = S.stop_verdict(st([lg(2), lg(3), lg(5.5)]), now_h(7), SH)
        self.assertIn("taken at 2 h and 5 h", why)
        self.assertIn(f"{S0 + 2 * H}, {S0 + 19800}", why)


class LogDue(unittest.TestCase):
    def due(self, **kw):
        logs = kw.pop("logs", [])
        h = kw.pop("h")
        return S.log_due(st(logs, **kw), now_h(h), SH)

    def test_first_log_at_two_hours_exactly(self):
        self.assertFalse(S.log_due(st(), now_h(2) - 1, SH))
        self.assertTrue(S.log_due(st(), now_h(2), SH))
        self.assertTrue(S.log_due(st(), now_h(2) + 1, SH))
        self.assertFalse(S.log_due(st(), now_h(0), SH))

    def test_not_owed_when_not_stage_2_held_or_waiting(self):
        self.assertTrue(S.log_due(st(), now_h(3), SH))
        self.assertFalse(S.log_due(st(stage=3), now_h(3), SH))
        self.assertFalse(S.log_due(st(stage=1), now_h(3), SH))
        self.assertFalse(S.log_due(st(held={"by": "x"}), now_h(3), SH))
        self.assertFalse(S.log_due(st(waiting_on={"target": "x"}), now_h(3), SH))

    def test_a_log_at_or_after_now_means_not_due(self):
        a = lg(2, taken=False)
        self.assertFalse(S.log_due(st([a]), a["ts"], SH))
        self.assertFalse(S.log_due(st([a]), a["ts"] - 1, SH))
        self.assertTrue(S.log_due(st([a]), a["ts"] + 1, SH))
        b = lg(2)
        self.assertFalse(S.log_due(st([b]), b["ts"], SH))

    def test_the_LAST_log_of_the_visit_decides_not_the_first(self):
        two = [lg(1, taken=False), lg(3, taken=False)]
        self.assertFalse(S.log_due(st(two), now_h(2.5), SH))                                 # the last is ahead of now
        self.assertFalse(S.log_due(st(two), now_h(3), SH))
        self.assertTrue(S.log_due(st(two), now_h(3) + 1, SH))

    def test_the_wait_clear_moves_the_first_log(self):
        w = {"ts": S0 + 3 * H, "at": 3 * H}
        self.assertFalse(S.log_due(st(wait_cleared=w), now_h(5) - 1, SH))
        self.assertTrue(S.log_due(st(wait_cleared=w), now_h(5), SH))
        self.assertFalse(S.log_due(st(wait_cleared={"ts": S0 + 3 * H}), now_h(2) - 1, SH))       # no 'at': 0
        self.assertTrue(S.log_due(st(wait_cleared={"ts": S0 + 3 * H}), now_h(2), SH))

    def test_a_row_that_stayed_waits_for_the_evidence(self):
        s = dict(build_stayed=S0 + H, evidence_ts=S0 + 4 * H, evidence_at=4 * H)
        self.assertFalse(S.log_due(st(**s), now_h(6) - 1, SH))
        self.assertTrue(S.log_due(st(**s), now_h(6), SH))
        s = dict(build_stayed=0, evidence_ts=S0 + 4 * H, evidence_at=4 * H)                                          # stayed at 0 is still stayed
        self.assertFalse(S.log_due(st(**s), now_h(6) - 1, SH))
        self.assertTrue(S.log_due(st(**s), now_h(6), SH))
        s = dict(build_stayed=S0 + H)                                                        # no evidence_at: 0
        self.assertTrue(S.log_due(st(**s), now_h(2), SH))
        self.assertFalse(S.log_due(st(**s), now_h(2) - 1, SH))
        s = dict(evidence_ts=S0 + 4 * H, evidence_at=4 * H)                                                          # not stayed: the evidence does not count
        self.assertTrue(S.log_due(st(**s), now_h(2), SH))

    def test_the_evidence_does_not_pull_the_base_back_before_the_wait_clear(self):
        s = dict(build_stayed=S0 + H, evidence_ts=S0 + 1 * H, evidence_at=1 * H, wait_cleared={"ts": S0 + 3 * H, "at": 3 * H})
        self.assertFalse(S.log_due(st(**s), now_h(5) - 1, SH))
        self.assertTrue(S.log_due(st(**s), now_h(5), SH))

    def test_second_log_three_hours_after_the_first_exactly(self):
        a = [lg(2)]
        self.assertFalse(S.log_due(st(a), now_h(5) - 1, SH))
        self.assertTrue(S.log_due(st(a), now_h(5), SH))
        self.assertTrue(S.log_due(st(a), now_h(5) + 1, SH))
        self.assertTrue(S.log_due(st(a), now_h(9), SH))
        self.assertFalse(S.log_due(st(a), now_h(2) + 1, SH))                                 # not the 2 h clock again
        a = [lg(2.5)]                                                                        # measured from the first LOG, not the entry
        self.assertFalse(S.log_due(st(a), now_h(5.5) - 1, SH))
        self.assertTrue(S.log_due(st(a), now_h(5.5), SH))

    def test_no_third_log_when_the_pair_is_there(self):
        self.assertFalse(S.log_due(st([lg(2), lg(5)]), now_h(9), SH))
        self.assertFalse(S.log_due(st([lg(2), lg(6)]), now_h(9), SH))
        self.assertTrue(S.log_due(st([lg(2), lg(4)]), now_h(5), SH))                          # the pair is closer than 3 h: another is owed
        self.assertFalse(S.log_due(st([lg(2), lg(4)]), now_h(5) - 1, SH))                     # counted from the first log

    def test_another_ruling_changes_the_gap(self):
        self.assertFalse(S.log_due(st([lg(1)]), now_h(5) - 1, (1, 5, 6)))
        self.assertTrue(S.log_due(st([lg(1)]), now_h(5), (1, 5, 6)))
        self.assertFalse(S.log_due(st(), now_h(1) - 1, (1, 5, 6)))
        self.assertTrue(S.log_due(st(), now_h(1), (1, 5, 6)))

    def test_logs_not_counted_do_not_close_the_first(self):
        self.assertTrue(S.log_due(st([lg(1, taken=False)]), now_h(2), SH))
        self.assertTrue(S.log_due(st([lg(1, unknown=True)]), now_h(2), SH))

    def test_time_on_hold_is_not_building(self):
        s = st(flags={"paused_in_stage": H})
        self.assertFalse(S.log_due(s, now_h(3) - 1, SH))
        self.assertTrue(S.log_due(s, now_h(3), SH))


if __name__ == "__main__":
    unittest.main()
