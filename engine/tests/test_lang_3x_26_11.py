"""Lang t3x, 26-11, on 6b2bbf9: tests for the findings F1-F5 of the r3x read (leads/Lang-r3x-6b2bbf9-26-11.md, skeptic leads/Lang-skeptic-6b2bbf9-26-11.md).
New file only, no existing test touched. Goes to build/tests/. Scratch databases only.

F3 (3.2, BP:84; scheduler.py:472-475): FAILS on 6b2bbf9. PROVISIONAL: no ruling says when the count is taken; the test reads box 3.2 "every 4 h count" with 3.7
   "each alert is one event and one report line" as: the line of one BALANCE_COUNT event is fixed, a later read of the same seq gives the same text.
F1 (3.6, core.mjs:1049): passes on 6b2bbf9, kills M36d (`&& c.id !== e.cut`). PROVISIONAL: the refusal of a start over an open cut is Hawkeye's build of BP:88
   (169eb69), no ruling names the same-id case; the test holds what the code does today.
F2 (3.6): passes on 6b2bbf9, kills M36e (reason "a cut is open on this ticket: ..." with no id). PROVISIONAL: "names the open cut" is Hawkeye's own claim
   (test_3_6_26_11 name), not a ruling. The cut ids here are not English words, so the article "a" cannot meet the test (test_3_6_26_11.py:44 can be).
F5 (3.8, scheduler.py:110, :144): passes on 6b2bbf9, kills M38b (shown keyed on "CHASE" instead of "STALLED"). PROVISIONAL: "a line names the work_state the
   sweep leaves" is Hawkeye's reading of BP:90 (test_3_8_26_11 docstring), not a ruling. Row: stage 2, loop 2 escalated (two chases), then activity, then
   quiet 2 h: the sweep sends STALLED and no CHASE (the Head has it).
F4 (3.8): QUESTION FOR THE HEAD. An active row quiet 2 h: CHECKLIST.md:867 says "no longer chased"; the code (scheduler.py:110, :145) and
   test_3_8_26_11.py:79 chase it. Both readings are written below and both are SKIPPED; nothing is picked. Set LANG_T3X_F4=1 to run them (one of the two fails).
"""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from bifrost.common import work_state_of  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
F4_WHY = "QUESTION FOR THE HEAD (F4): is an active row quiet 2 h chased? CHECKLIST.md:867 says no, the code chases it. Not picked; LANG_T3X_F4=1 runs it."


def load(rows):
    con = db.migrate(db.connect())
    for ticket, t in rows.items():
        for n, (by, ev, ts) in enumerate(t.log):
            got = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"{ticket}-o{n}", "ts": ts}, XE)
            assert got["status"] == "accepted", (ticket, ev, got)
    return con


def at(t, sec, by, ev):
    t.ts = t.s["stage_since"] + int(sec) - 60                              # XT.do adds 60 s
    t.do(by, ev)


def building(who):
    t = XT(1)
    t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})
    return t


def stored_ws(con, ticket):
    return work_state_of(view(json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (ticket,)).fetchone()[0])))


def ws_word(line):
    return line.split(" · ")[1].split(" ")[0]


class F3BalanceLineIsFixed(unittest.TestCase):
    """PROVISIONAL (no ruling on when the count is taken; reading of BP:84 with 3.7)."""
    def test_f3_the_balance_line_of_one_seq_is_the_same_when_read_again_after_a_later_assignment(self):
        con = load({"B1": building("fde-a"), "T1": XT(1)})
        t1 = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='T1'").fetchone()[0])
        scheduler.run_once(con, view(t1)["stage_since"] + 4 * H, XE)
        first = [(seq, x) for seq, tk, x in scheduler.report_lines(con) if tk == "T1" and "build balance" in x]
        self.assertEqual(len(first), 1, first)
        self.assertIn("fde-a 1 (9 below target 10)", first[0][1], "the count when the event was written")
        b2 = building("fde-a")
        for n, (by, ev, ts) in enumerate(b2.log):
            self.assertEqual(ledger.submit(con, {"ticket": "B2", "event": ev, "signed_by": by, "order_ref": f"B2-o{n}", "ts": ts}, XE)["status"], "accepted")
        again = [(seq, x) for seq, tk, x in scheduler.report_lines(con) if tk == "T1" and "build balance" in x]
        self.assertEqual(again, first, "one event, one line: a later assignment must not change the line of an earlier BALANCE_COUNT")


class F1F2OpenCut(unittest.TestCase):
    """PROVISIONAL (Hawkeye's build of BP:88 in 169eb69; no ruling on the same-id case or on the reason text)."""
    OPEN, OTHER = "k7", "q9"

    def setUp(self):
        self.con = db.migrate(db.connect())
        self.n = 0
        t = XT(8)
        self.assertEqual(t.stage, 7)
        for by, ev, ts in t.log:
            self.assertEqual(self.send(by, ev, ts)["status"], "accepted")
        self.t0 = t.ts + H
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": self.OPEN}, self.t0)["status"], "accepted")

    def send(self, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": ts}, XE)

    def cut(self):
        c = json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])["context"]["flags"]["cut"]
        return c["id"], c["started"], c["done"]

    def test_f1_a_second_start_with_the_open_cuts_own_id_is_refused_and_its_start_kept(self):
        for by in ("Head", "Scheduler"):
            with self.subTest(by=by):
                got = self.send(by, {"kind": "CUT_STARTED", "cut": self.OPEN}, self.t0 + 5 * H)
                self.assertEqual(got["status"], "rejected", got)
                self.assertEqual(self.cut(), (self.OPEN, self.t0, None), "the open cut's 6 h clock is not restarted")

    def test_f1_the_open_cut_still_alerts_at_6h_from_its_first_start(self):
        self.send("Head", {"kind": "CUT_STARTED", "cut": self.OPEN}, self.t0 + 5 * H)
        scheduler.run_once(self.con, self.t0 + 6 * H, XE)
        got = [e["cut"] for e in (json.loads(r[0]) for r in self.con.execute("SELECT event FROM events ORDER BY seq")) if e["kind"] == "CUT_ALERT"]
        self.assertEqual(got, [self.OPEN])

    def test_f2_the_refusal_names_the_open_cut(self):
        got = self.send("Head", {"kind": "CUT_STARTED", "cut": self.OTHER}, self.t0 + H)
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn(self.OPEN, got["reason"].replace(":", " ").split(), got["reason"])
        self.assertNotIn(self.OTHER, got["reason"], "it names the open cut, not the one asked for")


class F5EscalatedStage2Row(unittest.TestCase):
    """PROVISIONAL (Hawkeye's reading of BP:90: a line names the work_state the sweep leaves; no ruling)."""
    def setUp(self):
        t = XT(2)
        at(t, 2 * H, "Scheduler", {"kind": "STALLED"})
        at(t, 2 * H, "Scheduler", {"kind": "CHASE"})
        at(t, 4 * H, "Scheduler", {"kind": "CHASE"})
        self.assertIsNotNone(t.s["loops"]["2"]["escalated"], "two chases escalate the stage 2 loop")
        at(t, 4 * H + 60, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertEqual((t.stage, work_state_of(t.s)), (2, "active"))
        self.now = t.s["stage_since"] + int(6.1 * H)                       # quiet 2 h since the push
        self.kinds = [e["event"]["kind"] for e in scheduler.due("E", t.s, self.now)]
        self.con = load({"E": t})
        self.got = scheduler.build_activity(self.con, self.now)

    def test_f5_the_case_the_sweep_stalls_but_does_not_chase(self):
        self.assertIn("STALLED", self.kinds)
        self.assertNotIn("CHASE", self.kinds, "scheduler.py:110: the loop is escalated, the Head has it")

    def test_f5_the_line_reads_stalled_and_is_not_chased(self):
        self.assertEqual([(tk, ws_word(line), c) for tk, line, c in self.got], [("E", "stalled", False)], self.got)

    def test_f5_the_line_names_the_work_state_stored_after_the_sweep(self):
        res = scheduler.run_once(self.con, self.now, XE)
        self.assertEqual(res["rejected"], 0, res)
        self.assertEqual(ws_word(self.got[0][1]), stored_ws(self.con, "E"))


class F4QuietActiveRow(unittest.TestCase):
    """QUESTION FOR THE HEAD: both readings, both skipped. Not picked."""
    def setUp(self):
        t = XT(2)
        at(t, 0.5 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertEqual(work_state_of(t.s), "active")
        self.now = t.s["stage_since"] + 3 * H                              # quiet 2.5 h (test_3_8_26_11 AQ)
        self.got = {tk: c for tk, _, c in scheduler.build_activity(load({"AQ": t}), self.now)}

    @unittest.skipUnless(os.environ.get("LANG_T3X_F4") == "1", F4_WHY)
    def test_f4_reading_checklist_867_the_quiet_active_row_is_not_chased(self):
        self.assertEqual(self.got, {"AQ": False})

    @unittest.skipUnless(os.environ.get("LANG_T3X_F4") == "1", F4_WHY)
    def test_f4_reading_code_the_quiet_active_row_is_stalled_and_chased(self):
        self.assertEqual(self.got, {"AQ": True})


if __name__ == "__main__":
    unittest.main()
