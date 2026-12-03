"""Row 2046 (G11) follow-up 3: a behaviour the install doc states, pinned so the doc cannot overclaim.
A row with no plan entry is NOT CHECKED and keeps its OLD rank: after --apply ranks can still collide, rc 2.
Helpers come from test_g11_plan_tick.py (imported, not copied)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_g11_plan_tick import Base, SUMMARY, row, hint  # noqa: E402


class Unplanned(Base):
    def test_a_row_without_a_plan_entry_keeps_its_old_rank_and_may_collide(self):
        rows = {"10": row(1, "P0", rank=5), "20": row(1, "P1", rank=1), "30": row(1, "P2", rank=2)}
        code, out, g, b = self.run_apply(rows, {"10": hint(), "30": hint()})
        self.assertEqual(code, 2, out)
        got = {c["key"]: c["new"]["rank"] for c in g.calls}
        self.assertEqual(got, {"10": 0, "30": 1})      # 20 is not written: its old rank 1 now equals the rank of 30
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "2", "2", "1"), out)
        self.assertEqual(b.row("20")["rank"], 1)


if __name__ == "__main__":
    unittest.main()
