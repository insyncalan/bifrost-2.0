"""Plan item 8.6 [W] (Human ruling 24-11 ~19:30; design 10.2): every report and the read API show "Stage · work-state" with the reason, never "no output" for a held or waiting row.
One row per work_state (the six of core.mjs WORK_STATES), each through every path that shows a row: scheduler.state_line (the 3.8 build-activity report), the read API brief
(/api/ticket/<id>, /api/tickets, /api/held), and the 3.7 report beside each line (scheduler.report_states, /api/report "shown"). The 3.7 line's own text is not changed here (others' tests
hold it exactly). Scratch databases only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import common, db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
WORK_STATES = ("queued", "active", "waiting_on", "hold", "stalled", "done_pending_check")      # build/xstate/core.mjs WORK_STATES
SHOWN = {"queued": "2 Building · queued",
         "active": "2 Building · active",
         "waiting_on": "2 Building · waiting_on #1602 push",
         "hold": "2 Building · hold (Head, waits for the push)",
         "stalled": "2 Building · stalled",
         "done_pending_check": "6 Merged · done_pending_check"}
TICKET = {ws: str(1601 + n) for n, ws in enumerate(WORK_STATES)}


def at(t, sec, by, ev):
    t.ts = t.s["stage_since"] + int(sec) - 60                              # XT.do adds 60 s
    t.do(by, ev)


def make(ws):
    t = XT(7 if ws == "done_pending_check" else 2)
    if ws == "active":
        at(t, H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
    elif ws == "waiting_on":
        at(t, 60, "Head", {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1, "set_by": "Head"})
    elif ws == "hold":
        at(t, 60, "Head", {"kind": "SET_HOLD", "why": "waits for the push", "release_condition": "#1602 pushed"})
    elif ws == "stalled":
        at(t, 2 * H, "Scheduler", {"kind": "STALLED", "hours": 2})
    return t


def loaded():
    con, rows = db.migrate(db.connect()), {}
    for ws in WORK_STATES:
        t = rows[ws] = make(ws)
        for n, (by, ev, ts) in enumerate(t.log):
            r = ledger.submit(con, {"ticket": TICKET[ws], "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
            assert r["status"] == "accepted", (ws, r)
    return con, rows


class EveryWorkState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con, cls.rows = loaded()

    def test_the_six_rows_are_the_six_work_states(self):
        self.assertEqual({ws: t.s["work_state"] for ws, t in self.rows.items()}, {ws: ws for ws in WORK_STATES})

    def test_work_text_is_stage_dot_work_state_with_the_reason(self):
        for ws in WORK_STATES:
            self.assertEqual(common.work_text(self.rows[ws].s), SHOWN[ws], ws)

    def test_the_build_activity_line_says_it(self):
        for ws in WORK_STATES:
            self.assertEqual(scheduler.state_line(TICKET[ws], self.rows[ws].s), f"{TICKET[ws]}: {SHOWN[ws]}", ws)

    def test_api_ticket_says_it(self):
        for ws in WORK_STATES:
            st, b = readapi.route(self.con, "/api/ticket/" + TICKET[ws])
            self.assertEqual((st, b["work_state"], b["shown"]), (200, ws, SHOWN[ws]), ws)

    def test_api_tickets_says_it_for_every_row(self):
        st, b = readapi.route(self.con, "/api/tickets")
        self.assertEqual(st, 200)
        self.assertEqual({r["ticket"]: (r["work_state"], r["shown"]) for r in b["tickets"]}, {TICKET[ws]: (ws, SHOWN[ws]) for ws in WORK_STATES})

    def test_api_held_says_the_hold_and_its_reason(self):
        st, b = readapi.route(self.con, "/api/held")
        self.assertEqual((st, [(r["ticket"], r["shown"]) for r in b["held"]]), (200, [(TICKET["hold"], SHOWN["hold"])]))

    def test_the_report_says_it_beside_one_line_per_work_state(self):
        fake = lambda con, since=0: [{"seq": 100 + n, "ticket": TICKET[ws], "event": {"kind": "STUCK_CHECK", "hours": 5}} for n, ws in enumerate(WORK_STATES)]
        saved = readapi.scheduler_events
        readapi.scheduler_events = fake                                    # the events are made up; the rows' states are the database's, read through the read API
        try:
            got = scheduler.report_states(self.con)
            plain = scheduler.report_lines(self.con)
            st, b = readapi.route(self.con, "/api/report")
        finally:
            readapi.scheduler_events = saved
        self.assertEqual([(t, w) for _, t, _, w in got], [(TICKET[ws], SHOWN[ws]) for ws in WORK_STATES])
        self.assertEqual([x[:3] for x in got], plain)                     # the line's text is report_lines' own
        self.assertEqual((st, [(x["ticket"], x["shown"]) for x in b["lines"]]), (200, [(TICKET[ws], SHOWN[ws]) for ws in WORK_STATES]))

    def test_no_held_or_waiting_row_is_no_output(self):
        for ws in ("hold", "waiting_on"):
            for text in (common.work_text(self.rows[ws].s), readapi.route(self.con, "/api/ticket/" + TICKET[ws])[1]["shown"]):
                self.assertNotIn("no output", text, ws)
                self.assertNotIn("no build output", text, ws)


class TheRealReport(unittest.TestCase):
    """End to end: a sweep 80 h on. Each /api/report line carries its row's "Stage · work-state" now; the held row's line names the hold and its reason, none says 'no output'."""

    def test_every_line_of_a_sweep_carries_the_row_now(self):
        con, rows = loaded()
        now = rows["hold"].s["held"]["since"] + 80 * H
        scheduler.run_once(con, now, XE)
        st, b = readapi.route(con, "/api/report?now=%d" % now)
        self.assertEqual(st, 200)
        self.assertTrue(b["lines"])
        lines = {x["seq"]: x for x in b["lines"]}
        self.assertEqual([(s, t, x) for s, t, x in scheduler.report_lines(con, 0, now)], [(q, lines[q]["ticket"], lines[q]["text"]) for q in sorted(lines)])
        for x in b["lines"]:
            self.assertEqual(x["shown"], readapi.route(con, "/api/ticket/" + x["ticket"])[1]["shown"], x)
        held = [x for x in b["lines"] if x["ticket"] == TICKET["hold"]]
        self.assertTrue(held, b["lines"])
        for x in held:
            self.assertEqual(x["shown"], SHOWN["hold"])
            self.assertNotIn("no output", x["text"] + x["shown"])
        for x in b["lines"]:
            if x["ticket"] in (TICKET["hold"], TICKET["waiting_on"]):
                self.assertNotIn("no build output", x["text"], x)


class Edges(unittest.TestCase):
    def test_a_hold_with_a_wait_names_both(self):
        t = make("hold")
        at(t, 120, "Head", {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1, "set_by": "Head"})
        self.assertEqual(common.work_text(t.s), "2 Building · hold (Head, waits for the push, waits #1602 push)")

    def test_a_state_stored_before_work_state_reads_queued_or_hold(self):
        s = dict(XT(2).s)
        s.pop("work_state")
        self.assertEqual(common.work_text(s), "2 Building · queued")
        self.assertEqual(common.work_text(dict(s, held={"reason": "old hold"})), "2 Building · hold (no role recorded, old hold)")

    def test_an_unknown_ticket_has_no_shown(self):
        saved = readapi.scheduler_events
        readapi.scheduler_events = lambda con, since=0: [{"seq": 1, "ticket": "nope", "event": {"kind": "STUCK_CHECK", "hours": 1}}]
        try:
            self.assertEqual(scheduler.report_states(db.migrate(db.connect())), [(1, "nope", "ticket nope: check, 1 h in this stage", None)])
        finally:
            readapi.scheduler_events = saved


if __name__ == "__main__":
    unittest.main()
