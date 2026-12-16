"""Row 2364: tools/build_progress_tick.py has a per-tick deadline (TICK_DEADLINE 90 s from the start of the tick, read from the injected clock) and FETCH_TIMEOUT 30 s, so a tick with many cold
fetches ends before the cron's `timeout -k 10 120` kills it. Fakes only: the clock moves only when the fake fetch runs (50 s per fetch); Dum-E, the mirror, the bundle and the KV move are recording fakes."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import build_progress_tick  # noqa: E402
from bifrost import back_move  # noqa: E402
from test_g11_v2136_build_stopped_kv_move import Base, NOW, entry  # noqa: E402

ROWS4 = {t: {"stage": 2, "stage_numbering": 2} for t in ("10", "20", "30", "40")}
DEADLINE_LINE = "NOT CHECKED: tick deadline, next tick"


class Deadline(Base):
    def setUp(self):
        super().setUp()
        self.clk = [NOW]
        self.fetched = []

    def slow_fetch(self, step):
        def fetch(branch):
            self.fetched.append(branch)
            self.clk[0] += step      # the fake fetch takes `step` seconds of tick time
            return 0
        return fetch

    def tick(self, step, extra=("--apply",), tickets=("10", "20", "30", "40")):
        self.fresh_log()
        argv = ["--results", self.results({t: entry() for t in tickets}), "--bundle-dir", os.path.join(self.dir, "state")] + list(extra)
        if "--apply" in extra:
            argv += ["--kv", "--runlog", self.runlog, "--switch", self.switch]
        rows = {t: ROWS4[t] for t in tickets}
        with mock.patch.object(build_progress_tick, "fetch_branch", self.slow_fetch(step)), \
                mock.patch.object(back_move, "run_kv", create=True, return_value=(0, ["applied: KV stage 2 -> 1"])) as rk:
            rc = build_progress_tick.main(argv, reader=lambda: (rows, []), out=self.lines.append, clock=lambda: self.clk[0], runner=self.runner, kv_open=self.kv_open)
        return rc, rk

    def test_fetch_timeout_is_30_seconds(self):      # AP1
        self.assertEqual(build_progress_tick.FETCH_TIMEOUT, 30)
        self.assertEqual(build_progress_tick.TICK_DEADLINE, 90)

    def test_after_the_deadline_the_rest_is_not_checked_and_nothing_runs(self):      # AP2
        rc, rk = self.tick(50, extra=())      # dry: ticket 10 at 0 s, 20 at 50 s, 30 at 100 s (> 90), 40 at 100 s
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(self.fetched, ["row-10", "row-20"])
        for t in ("30", "40"):
            self.assertIn("ticket %s %s" % (t, DEADLINE_LINE), self.lines)
        self.assertEqual(len([l for l in self.lines if DEADLINE_LINE in l]), 2, self.lines)
        self.assertFalse(any("ticket 30 BUILD_STOPPED" in l or "ticket 40 BUILD_STOPPED" in l for l in self.lines), self.lines)

    def test_tickets_before_the_deadline_are_stopped_as_before(self):      # AP3: 1 fetch, 1 bundle, 1 move per ticket
        rc, rk = self.tick(50)
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(self.fetched, ["row-10", "row-20"])
        self.assertEqual(len(self.ran), 2, self.ran)      # 2 bundles
        self.assertEqual([a[-1] for a in self.ran], ["refs/mirror/heads/row-10", "refs/mirror/heads/row-20"])
        self.assertEqual(rk.call_count, 2)      # 2 moves
        self.assertEqual(sorted(f for f in os.listdir(os.path.join(self.dir, "state")) if f.endswith(".done")), ["build-stop-10-%d.done" % 1700000000, "build-stop-20-%d.done" % 1700000000])
        self.assertFalse(any("30" in f or "40" in f for f in os.listdir(os.path.join(self.dir, "state"))), "no record for a ticket after the deadline")

    def test_a_fast_tick_is_unchanged(self):      # AP4
        rc, rk = self.tick(0)
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(self.fetched, ["row-10", "row-20", "row-30", "row-40"])
        self.assertFalse(any("tick deadline" in l for l in self.lines), self.lines)
        self.assertEqual((len(self.ran), rk.call_count), (4, 4))

    def test_the_deadline_tick_exits_2_and_logs(self):      # AP5
        rc, _ = self.tick(50)
        self.assertEqual(rc, 2)
        with open(self.runlog) as f:
            last = [l for l in f.read().splitlines() if l.strip()][-1]
        self.assertIn('"rc": 2', last, last)
        self.assertEqual(open(self.runlog).read().count("\n"), 4)      # the 3 clean lines of fresh_log + this tick's one line


if __name__ == "__main__":
    unittest.main()
