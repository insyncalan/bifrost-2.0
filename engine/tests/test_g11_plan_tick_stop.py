"""Row 2046 (G11) follow-up 2: tools/plan_tick.py --apply never ranks around a hole.
(A) a row whose stage is not an int 0..8 is unreadable: --apply writes nothing (a rank beside it could collide).
(B) every failure in the write loop (row gone, stage changed, a write that raises) stops the run like a KV read error: NOT CHECKED, no later row, rc 2.
(C) after a stop the ranks may collide until the next run; a second --apply, fault cleared, rewrites every row to one collision-free order.
Helpers come from test_g11_plan_tick.py and test_g11_plan_tick_unreadable.py (imported, not copied)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_g11_plan_tick import Base, SUMMARY, FakeGuard, ledger, row, hint  # noqa: E402
from test_g11_plan_tick_unreadable import PLAN, second_get  # noqa: E402


def ranked(**old):
    return {"10": row(1, "P0", rank=2), "20": row(1, "P1", rank=0), "30": row(1, "P2", rank=1)}


class BadStage(Base):
    def apply_with_stage(self, stage, drop=False):
        rows = ranked()
        if drop:
            del rows["20"]["stage"]
        else:
            rows["20"]["stage"] = stage
        code, out, g, b = self.run_apply(rows, PLAN)
        return code, out, g, b

    def test_apply_writes_nothing_for_a_stage_that_is_not_0_to_8(self):
        for stage in ["x", 9, -1, True, 1.0, None, "1", [1]]:
            with self.subTest(stage=repr(stage)):
                code, out, g, b = self.apply_with_stage(stage)
                self.assertEqual(code, 2, out)
                self.assertEqual(g.calls, [])
                self.assertEqual(b.updates, [])
                self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
                self.assertEqual(SUMMARY.match(out[-1]).group(4), "0", out)
                self.assertEqual(self.log_entries()[-1]["rc"], 2)

    def test_apply_writes_nothing_when_the_stage_is_missing(self):
        code, out, g, b = self.apply_with_stage(None, drop=True)
        self.assertEqual((code, g.calls), (2, []))
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)

    def test_dry_run_still_plans_the_other_rows(self):
        rows = ranked()
        rows["20"]["stage"] = "x"
        code, out, g, b = self.run_tool(rows, PLAN)
        self.assertEqual(code, 2)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "2", "0", "1"), out)

    def test_a_valid_later_stage_is_still_fine(self):
        rows = ranked()
        rows["20"]["stage"] = 5
        code, out, g, b = self.run_apply(rows, PLAN)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(c["key"] for c in g.calls), ["10", "30"])


class RaisingGuard(FakeGuard):
    def __init__(self, bad):
        super().__init__()
        self.bad = bad

    async def write(self, b, key, new, **kw):
        if key == self.bad:
            raise RuntimeError("guard down")
        return await super().write(b, key, new, **kw)


def faulted(kind):
    """-> (ledger parts) where the write of row 20 fails in the way kind says"""
    rows = ranked()
    k, g, b = ledger(rows)
    if kind == "gone":
        second_get(b, "20", lambda e: None)
    elif kind == "stage":
        second_get(b, "20", lambda e: type(e)(json.dumps(row(2, "P1")).encode(), e.revision))
    elif kind == "guard":
        g = RaisingGuard("20")
        k.guard = g
    return k, g, b


class StopOnAnyFailure(Base):
    def check_stopped(self, kind, written_keys=("10",)):
        code, out, g, b = self.run_apply(None, PLAN, kv=faulted(kind))
        self.assertEqual(code, 2, out)
        self.assertEqual([c["key"] for c in g.calls], list(written_keys), kind)      # 30 is never written
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", str(len(written_keys)), "1"), out)
        self.assertEqual(self.log_entries()[-1]["rc"], 2)

    def test_row_that_vanished_stops_the_run(self):
        self.check_stopped("gone")

    def test_row_that_changed_stage_stops_the_run(self):
        self.check_stopped("stage")

    def test_a_write_that_raises_stops_the_run(self):
        self.check_stopped("guard")

    def test_failure_on_the_last_row_is_still_one_line_and_rc_2(self):
        rows = ranked()
        k, g, b = ledger(rows)
        k.guard = g = RaisingGuard("30")
        code, out, g, b = self.run_apply(None, PLAN, kv=(k, g, b))
        self.assertEqual(code, 2, out)
        self.assertEqual([c["key"] for c in g.calls], ["10", "20"])
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "2", "1"), out)


class SecondRunHeals(Base):
    def test_ranks_collide_after_a_stop_and_one_more_apply_fixes_them(self):
        old = ranked()
        k, g, b = faulted("guard")
        code, out, g, b = self.run_apply(None, PLAN, kv=(k, g, b))
        self.assertEqual(code, 2, out)
        self.assertEqual([c["key"] for c in g.calls], ["10"])
        mid = {t: dict(r) for t, r in old.items()}
        for c in g.calls:
            mid[c["key"]] = c["new"]
        mid_ranks = sorted(r["rank"] for r in mid.values())
        self.assertNotEqual(mid_ranks, [0, 1, 2], mid_ranks)      # 10 now holds rank 0, 20 still holds its old rank 0: they collide
        # the fault is cleared: the next apply ranks every row again
        code, out, g2, b2 = self.run_apply(mid, PLAN)
        self.assertEqual(code, 0, out)
        got = {c["key"]: c["new"] for c in g2.calls}
        self.assertEqual(sorted(got), ["10", "20", "30"])
        self.assertEqual(sorted(r["rank"] for r in got.values()), [0, 1, 2])
        self.assertEqual({t: r["rank"] for t, r in got.items()}, {"10": 0, "20": 1, "30": 2})
        self.assertEqual({t: r["build_order"] for t, r in got.items()}, {"10": 1, "20": 2, "30": 3})
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "3", "0"), out)


class StoppedSummary(Base):
    def test_log_summary_is_the_console_line_once(self):
        with open(self.stop_path(), "w") as f:
            f.write("x")
        code, out, g, b = self.run_tool({"10": row(1)}, {"10": hint()})
        want = "plan-tick stopped: %s is present, nothing run" % self.stop_path()
        self.assertEqual((code, out[-1]), (0, want))
        e = self.log_entries()[-1]
        self.assertEqual((e["mode"], e["rc"], e["summary"]), ("stopped", 0, want))


if __name__ == "__main__":
    unittest.main()
