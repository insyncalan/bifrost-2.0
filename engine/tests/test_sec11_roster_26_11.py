"""Plan box 3.2 (docs/bifrost-2.0-build-plan-24-11.md:84): 'Stage 1: every 4 h count tickets in build per FDE (target 10, range 10 to 15); the Head fills the gap from stage 1.'
SEC11, PROVISIONAL, ALAN (Wanda 26-11 07:37, WO-M22713, on the 08:00 retro): "default roster cap, banner, stark". Before: an FDE with no row in build was named
(0, the whole target as the gap) only when a list was passed (scheduler.py balance()/report_lines fdes=). Here: the sweep counts with the default roster
("cap", "banner", "stark", the spelling of scheduler.py BUILD_LEADS and core.mjs LEADS: lower case) and stores it in the BALANCE_COUNT event's count like the rest;
the line read with no list names a roster FDE with no row as 0. An FDE not on the roster with a row is still counted. Box 3.2 stays unticked. Scratch database only."""
import json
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


class Roster(unittest.TestCase):
    def setUp(self):
        self.con = con = db.migrate(db.connect())
        put(con, "B1", building("fde-a"))            # not on the roster, with a row
        put(con, "B2", building("cap"))              # on the roster, with a row
        t1 = XT(1)
        put(con, "T1", t1)
        scheduler.run_once(con, t1.s["stage_since"] + 4 * H, XE)

    def lines(self, **kw):
        return [x for _, tk, x in scheduler.report_lines(self.con, **kw) if tk == "T1" and "build balance" in x]

    def event(self):
        (raw,), = self.con.execute("SELECT event FROM events WHERE ticket='T1' AND signed_by='Scheduler' AND event LIKE '%BALANCE_COUNT%'").fetchall()
        return json.loads(raw)

    def test_sec11_a_roster_fde_with_no_row_is_named_with_no_list_passed(self):
        (got,) = self.lines()
        self.assertIn("banner 0 (10 below target 10)", got)
        self.assertIn("stark 0 (10 below target 10)", got)

    def test_sec11_an_fde_not_on_the_roster_with_a_row_is_still_counted(self):
        (got,) = self.lines()
        self.assertIn("fde-a 1 (9 below target 10)", got)

    def test_sec11_a_roster_fde_with_a_row_is_counted_once(self):
        (got,) = self.lines()
        self.assertIn("cap 1 (9 below target 10)", got)
        self.assertNotIn("cap 0", got)

    def test_sec11_the_whole_line(self):
        (got,) = self.lines()
        self.assertEqual(got, "ticket T1: waiting in stage 1 for a builder (build balance count): in build per FDE (target 10, range 10 to 15): "
                              "banner 0 (10 below target 10), cap 1 (9 below target 10), fde-a 1 (9 below target 10), stark 0 (10 below target 10); "
                              "1 in stage 1: Head, fill the gap from stage 1")

    def test_sec11_the_roster_is_stored_in_the_count_like_the_rest(self):
        self.assertEqual(self.event()["count"], {"per_fde": {"banner": 0, "cap": 1, "fde-a": 1, "stark": 0}, "waiting_in_stage_1": 1, "target": 10, "range": [10, 15]})

    def test_sec11_the_line_needs_no_list_and_no_row_now(self):
        before = self.lines()
        self.con.execute("DELETE FROM tickets WHERE ticket != 'T1'")
        self.assertEqual(self.lines(), before)


class Spelling(unittest.TestCase):
    def test_sec11_the_roster_is_cap_banner_stark_in_lower_case(self):
        self.assertEqual(tuple(scheduler.FDE_ROSTER), ("cap", "banner", "stark"))
        self.assertEqual(set(scheduler.FDE_ROSTER), set(scheduler.BUILD_LEADS))

    def test_sec11_a_roster_name_in_other_letters_is_the_same_fde(self):
        rep = scheduler.balance([mk(2, "Banner")], fdes=scheduler.FDE_ROSTER)       # core.mjs:48 who(): a name is the same name in other letters or with a space
        self.assertEqual(rep["per_fde"], {"Banner": 1, "cap": 0, "stark": 0})


if __name__ == "__main__":
    unittest.main()
