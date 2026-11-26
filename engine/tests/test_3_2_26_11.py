"""Plan box 3.2 (docs/bifrost-2.0-build-plan-24-11.md:84): 'Stage 1: every 4 h count tickets in build per FDE (target 10, range 10 to 15); the Head fills the gap from stage 1.'
W1 (26-11): nothing in bifrost/ called balance(); an FDE with no row was never named; no over-15 line; the BALANCE_COUNT line carried no count.
Which names are the FDEs when no list is given is NOT ruled here: with no list only FDEs with a row in build are named. Scratch database only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def put(con, name, t):
    for by, ev, ts in t.log:
        ledger.submit(con, {"ticket": name, "event": ev, "signed_by": by, "order_ref": f"{name}-{ts}", "ts": ts}, XE)


def building(who):
    t = XT(1)
    t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})
    return t


def mk(stage, who=None):
    return {"exists": True, "stage": stage, "builder": {"actor": who} if who else None}


class Wired(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        con = db.migrate(db.connect())
        n = 0
        for who, k in (("fde-a", 3), ("fde-b", 12), ("fde-c", 16)):
            t = building(who)                       # one built log per FDE, stored k times under k names
            for _ in range(k):
                n += 1
                put(con, f"B{n}", t)
        t1 = XT(1)
        put(con, "T1", t1)
        scheduler.run_once(con, t1.s["stage_since"] + 4 * H, XE)
        cls.con = con
        cls.lines = [x for _, tk, x in scheduler.report_lines(con) if tk == "T1" and "build balance" in x]

    def test_c1_the_balance_count_line_carries_the_count_per_fde(self):
        self.assertEqual(len(self.lines), 1, self.lines)
        for part in ("fde-a 3", "fde-b 12", "fde-c 16"):
            self.assertIn(part, self.lines[0])

    def test_c2_below_target_names_the_gap(self):
        self.assertIn("fde-a 3 (7 below target 10)", self.lines[0])

    def test_c3_over_15_is_said(self):
        self.assertIn("fde-c 16 (over 15)", self.lines[0])

    def test_c4_in_the_range_is_the_bare_count(self):
        self.assertIn("fde-b 12,", self.lines[0])
        self.assertNotIn("fde-b 12 (", self.lines[0])

    def test_c5_the_head_fills_the_gap_from_stage_1(self):
        self.assertTrue(self.lines[0].endswith("1 in stage 1: Head, fill the gap from stage 1"), self.lines[0])

    def test_c7_the_line_still_starts_with_its_old_words(self):
        self.assertTrue(self.lines[0].startswith("ticket T1: waiting in stage 1 for a builder (build balance count)"), self.lines[0])

    def test_c6_a_listed_fde_at_the_read_is_not_added_to_the_stored_line(self):      # moved with SEC11 read time (Wanda 26-11 09:12): was test_c6_a_listed_fde_with_no_row_is_named_in_the_report
        line = [x for _, tk, x in scheduler.report_lines(self.con, fdes=["fde-z"]) if tk == "T1" and "build balance" in x][0]
        self.assertNotIn("fde-z", line)      # moved with SEC11 read time (Wanda 26-11 09:12): was self.assertIn("fde-z 0 (10 below target 10)", line)
        self.assertEqual(line, self.lines[0])


class Pure(unittest.TestCase):
    def test_c6_balance_names_a_listed_fde_with_no_row_as_0(self):
        rep = scheduler.balance([mk(2, "fde-a"), mk(1)], fdes=["fde-z", "fde-a"])
        self.assertEqual(rep["per_fde"], {"fde-a": 1, "fde-z": 0})
        self.assertEqual(rep["below_target"], {"fde-a": 9, "fde-z": 10})
        self.assertEqual(rep["waiting_in_stage_1"], 1)

    def test_c7_no_list_is_the_old_dict(self):
        self.assertEqual(scheduler.balance([mk(2, "x")]), {"per_fde": {"x": 1}, "below_target": {"x": 9}, "waiting_in_stage_1": 0, "target": 10, "range": [10, 15]})
        self.assertEqual(scheduler.line({"kind": "BALANCE_COUNT"}, "T1"), "ticket T1: waiting in stage 1 for a builder (build balance count)")

    def test_c2_c3_c4_the_bounds_10_and_15_are_in_the_range(self):
        rep = scheduler.balance([mk(2, "p")] * 9 + [mk(2, "q")] * 10 + [mk(2, "r")] * 15 + [mk(2, "s")] * 16 + [mk(1)] * 2)
        self.assertEqual(scheduler.balance_line("T1", rep),
                         "ticket T1: waiting in stage 1 for a builder (build balance count): in build per FDE (target 10, range 10 to 15): "
                         "p 9 (1 below target 10), q 10, r 15, s 16 (over 15); 2 in stage 1: Head, fill the gap from stage 1")

    def test_c5_no_fde_below_target_says_so_and_asks_for_no_fill(self):
        rep = scheduler.balance([mk(2, "q")] * 10 + [mk(1)])
        line = scheduler.balance_line("T1", rep)
        self.assertTrue(line.endswith("q 10; 1 in stage 1: no FDE below target"), line)
        self.assertNotIn("fill the gap", line)

    def test_no_fde_in_build_and_no_list(self):
        line = scheduler.balance_line("T1", scheduler.balance([mk(1)]))
        self.assertIn("in build per FDE (target 10, range 10 to 15): no FDE has a row in build; 1 in stage 1", line)


if __name__ == "__main__":
    unittest.main()
