"""Plan box 3.2 (docs/bifrost-2.0-build-plan-24-11.md:84): 'Stage 1: every 4 h count tickets in build per FDE (target 10, range 10 to 15); the Head fills the gap from stage 1.'
Lang F3 (26-11, read of d2a002f): the count was made when the report was read (scheduler.py report_lines), not when the sweep counted: the line of one BALANCE_COUNT event
changed after a later BUILDER_ASSIGNED ('fde-a 1' then 'fde-a 2'). Here: the sweep stores the count in the event; the line is made from the stored event only.
An event stored before the count was kept carries no count: its line says the count is not in the event (not checked), never a count made now. Scratch database only."""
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


def balance_lines(con, **kw):
    return [(seq, x) for seq, tk, x in scheduler.report_lines(con, **kw) if tk == "T1" and "build balance" in x]


class Stored(unittest.TestCase):
    def setUp(self):
        self.con = con = db.migrate(db.connect())
        put(con, "B1", building("fde-a"))
        put(con, "B2", building("fde-b"))
        put(con, "W1", XT(1))
        self.t1 = XT(1)
        put(con, "T1", self.t1)
        self.at = self.t1.s["stage_since"] + 4 * H
        scheduler.run_once(con, self.at, XE)

    def event(self):
        (raw,), = self.con.execute("SELECT event FROM events WHERE ticket='T1' AND signed_by='Scheduler' AND event LIKE '%BALANCE_COUNT%'").fetchall()
        return json.loads(raw)

    def test_f3_lang_probe_a_later_assignment_does_not_change_an_earlier_line(self):
        (seq, first), = balance_lines(self.con)
        self.assertIn("fde-a 1 (9 below target 10)", first)
        put(self.con, "B3", building("fde-a"))                     # one more build for fde-a, after the count
        (seq2, again), = balance_lines(self.con)
        self.assertEqual((seq2, again), (seq, first), "same seq, same line")

    def test_f3_the_event_carries_the_count_per_fde_and_the_waiting_count(self):
        ev = self.event()
        self.assertEqual(ev["count"], {"per_fde": {"banner": 0, "cap": 0, "fde-a": 1, "fde-b": 1, "stark": 0}, "waiting_in_stage_1": 2, "target": 10, "range": [10, 15]})      # moved with SEC11 (Wanda 26-11 07:37): was {"per_fde": {"fde-a": 1, "fde-b": 1}, ...}

    def test_f3_the_line_is_the_one_of_the_stored_count(self):
        (_, got), = balance_lines(self.con)
        self.assertEqual(got, "ticket T1: waiting in stage 1 for a builder (build balance count): in build per FDE (target 10, range 10 to 15): "
                              "banner 0 (10 below target 10), cap 0 (10 below target 10), fde-a 1 (9 below target 10), fde-b 1 (9 below target 10), stark 0 (10 below target 10); "
                              "2 in stage 1: Head, fill the gap from stage 1")      # moved with SEC11 (Wanda 26-11 07:37): was "fde-a 1 (9 below target 10), fde-b 1 (9 below target 10); 2 in stage 1: ..."

    def test_f3_a_rebuild_gives_the_same_line(self):
        before = balance_lines(self.con)
        ledger.rebuild(self.con, XE)
        self.assertEqual(balance_lines(self.con), before)

    def test_f3_the_line_needs_no_ticket_row(self):
        before = balance_lines(self.con)
        self.con.execute("DELETE FROM tickets WHERE ticket != 'T1'")      # what the rows say now is not read
        self.assertEqual(balance_lines(self.con), before)

    def test_f3_a_listed_fde_at_the_read_adds_nothing(self):      # moved with SEC11 read time (Wanda 26-11 09:12): was test_f3_a_listed_fde_with_no_row_then_is_0
        (_, got), = balance_lines(self.con, fdes=["fde-z", "fde-a"])
        self.assertIn("fde-a 1 (9 below target 10), fde-b 1 (9 below target 10), stark 0 (10 below target 10);", got)      # moved with SEC11 read time (Wanda 26-11 09:12): was "fde-a 1 (9 below target 10), fde-b 1 (9 below target 10), fde-z 0 (10 below target 10), stark 0 (10 below target 10);"
        self.assertNotIn("fde-z", got)
        self.assertEqual(balance_lines(self.con, fdes=["fde-z", "fde-a"]), balance_lines(self.con))

    def test_f3_the_next_count_is_its_own(self):
        put(self.con, "B3", building("fde-a"))
        scheduler.run_once(self.con, self.at + 4 * H, XE)
        lines = balance_lines(self.con)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("fde-a 1 (9 below target 10)", lines[0][1])
        self.assertIn("fde-a 2 (8 below target 10)", lines[1][1])


    def test_f3_one_sweep_one_count_whatever_lands_while_it_runs(self):
        put(self.con, "T2", XT(1))                                       # a second stage 1 row: two counts in one sweep
        t2 = json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T2'").fetchone()[0])["context"]["stage_since"]
        landed = []

        def between():
            if not landed:
                landed.append(1)
                put(self.con, "B3", building("fde-a"))                   # a build assigned while the sweep runs
        scheduler.run_once(self.con, max(self.at, t2) + 4 * H, XE, between)
        counts = [json.loads(e)["count"] for (e,) in self.con.execute("SELECT event FROM events WHERE signed_by='Scheduler' AND event LIKE '%BALANCE_COUNT%' AND ts > ? ORDER BY seq", (self.at,))]
        self.assertEqual(len(counts), 3, counts)                         # T1, T2 and W1 (W1 is in stage 1 too)
        self.assertEqual(counts[0], counts[1], "the count of one sweep is the one it read")
        self.assertEqual(counts[1], counts[2])
        self.assertEqual(counts[0]["per_fde"]["fde-a"], 1)


class Pure(unittest.TestCase):
    def test_f3_the_stored_target_and_range_are_the_ones_said(self):
        ev = {"kind": "BALANCE_COUNT", "count": {"per_fde": {"a": 11, "b": 13}, "waiting_in_stage_1": 0, "target": 12, "range": [12, 14]}}
        self.assertEqual(scheduler.stored_balance_line("T1", ev),
                         "ticket T1: waiting in stage 1 for a builder (build balance count): in build per FDE (target 12, range 12 to 14): a 11 (1 below target 12), b 13; 0 in stage 1: Head, fill the gap from stage 1")


class OldEvent(unittest.TestCase):
    def test_f3_an_event_with_no_count_folds_and_says_not_checked(self):
        con = db.migrate(db.connect())
        put(con, "B1", building("fde-a"))
        t = XT(1)
        t.do("Scheduler", {"kind": "BALANCE_COUNT"})                 # as stored before 26-11: no count
        put(con, "T1", t)
        self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0)
        (_, got), = balance_lines(con)
        self.assertEqual(got, "ticket T1: waiting in stage 1 for a builder (build balance count): the count is not in this event (stored before the count was kept): not checked")
        self.assertNotIn("fde-a", got)

    def test_f3_a_count_that_cannot_be_read_is_not_checked(self):
        for bad in ({"per_fde": "x"}, "3", {"per_fde": {"a": "1"}, "waiting_in_stage_1": 0, "target": 10, "range": [10, 15]}, {"per_fde": {}, "waiting_in_stage_1": None, "target": 10, "range": [10, 15]}):
            with self.subTest(bad=bad):
                self.assertEqual(scheduler.stored_balance_line("T1", {"kind": "BALANCE_COUNT", "count": bad}),
                                 "ticket T1: waiting in stage 1 for a builder (build balance count): the count in this event cannot be read: not checked")


class LangRD4(unittest.TestCase):
    """Lang's skeptic on 3c02ec9 (rD-4; Lang-rD-3c02ec9-26-11.md:25-27): three mutants of stored_balance_line survived:
    Mbelow_le (`n <= target`), Mtarget0 (a stored target 0 read as a count) and Mrange_len (the length check of the stored range removed)."""
    HEAD = "ticket T1: waiting in stage 1 for a builder (build balance count): "
    NOT_READ = HEAD + "the count in this event cannot be read: not checked"

    def line(self, count):
        return scheduler.stored_balance_line("T1", {"kind": "BALANCE_COUNT", "count": count})

    def test_rd4_an_fde_at_the_target_is_not_below_it(self):
        got = self.line({"per_fde": {"a": 10, "b": 9}, "waiting_in_stage_1": 1, "target": 10, "range": [10, 15]})
        self.assertEqual(got, self.HEAD + "in build per FDE (target 10, range 10 to 15): a 10, b 9 (1 below target 10); 1 in stage 1: Head, fill the gap from stage 1")

    def test_rd4_all_at_the_target_asks_for_nothing(self):
        got = self.line({"per_fde": {"a": 10}, "waiting_in_stage_1": 3, "target": 10, "range": [10, 15]})
        self.assertEqual(got, self.HEAD + "in build per FDE (target 10, range 10 to 15): a 10; 3 in stage 1: no FDE below target")

    def test_rd4_a_stored_target_0_cannot_be_read(self):
        self.assertEqual(self.line({"per_fde": {"a": 1}, "waiting_in_stage_1": 0, "target": 0, "range": [10, 15]}), self.NOT_READ)

    def test_rd4_a_stored_range_not_of_two_cannot_be_read(self):
        for rng in ([10], [10, 15, 20], []):
            with self.subTest(rng=rng):
                self.assertEqual(self.line({"per_fde": {"a": 1}, "waiting_in_stage_1": 0, "target": 10, "range": rng}), self.NOT_READ)


if __name__ == "__main__":
    unittest.main()
