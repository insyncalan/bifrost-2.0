"""Plan box 3.8 (BP:90; design 10.4, 10.5), 26-11: the hourly build-activity report and the stage-2 chase act only on rows whose work_state is stalled, or queued past
the cap; hold, waiting_on, done_pending_check and active rows are listed with their reason and never chased. Evidence asked: one row per work_state.
W1 26-11: an active row quiet past the 2 h quiet time was listed "· active" with chased True (the sweep stalls it and chases it in the same run).
Here: the report names a row by the work_state the machine stores after this sweep, so no line reads active (or hold, waiting_on, done_pending_check) and is chased.
LIMIT: work-state order as built in core.mjs (stalled before active and queued; DECISIONS 58 recommends that, the Head decides). Scratch databases only."""
import json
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
NEVER = ("hold", "waiting_on", "done_pending_check", "active")


def at(t, sec, by, ev):
    t.ts = t.s["stage_since"] + int(sec) - 60                              # XT.do adds 60 s
    t.do(by, ev)


def load(rows):
    con = db.migrate(db.connect())
    for ticket, t in rows.items():
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


def ws_word(line):
    """'T: 2 Building · stalled ...' -> 'stalled'."""
    return line.split(" · ")[1].split(" ")[0]


def stored_ws(con, ticket):
    return work_state_of(view(json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (ticket,)).fetchone()[0])))


def rows_one_per_state():
    r = {"QP": XT(2), "AF": XT(2), "AQ": XT(2), "W": XT(2), "HD": XT(2), "S": XT(2)}
    at(r["AF"], 2.5 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})                       # active, evidence 30 min before now
    at(r["AQ"], 0.5 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})                       # active, then quiet 2.5 h at now (W1's case)
    at(r["W"], 60, "Head", {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1, "set_by": "Head"})
    at(r["HD"], 60, "Head", {"kind": "SET_HOLD", "why": "waits for the push", "release_condition": "#1602 pushed"})
    at(r["S"], 2 * H, "Scheduler", {"kind": "STALLED"})
    now = r["QP"].s["stage_since"] + 3 * H
    r["M"] = XT(7)                                                           # merged, no DONE_CHECK: done_pending_check
    return r, now


class OneRowPerWorkState(unittest.TestCase):
    def setUp(self):
        self.rows, self.now = rows_one_per_state()
        self.pre = {t: work_state_of(x.s) for t, x in self.rows.items()}
        self.con = load(self.rows)
        self.got = {t: (line, c) for t, line, c in scheduler.build_activity(self.con, self.now)}

    def test_the_fixture_has_one_row_per_work_state(self):
        self.assertEqual(sorted(set(self.pre.values())), sorted(["queued", "active", "waiting_on", "hold", "stalled", "done_pending_check"]))
        self.assertEqual(self.pre["AQ"], "active")

    def test_every_row_is_listed(self):
        self.assertEqual(set(self.got), set(self.rows))

    def test_no_line_that_reads_hold_wait_done_pending_or_active_is_chased(self):
        bad = {t: line for t, (line, c) in self.got.items() if c and ws_word(line) in NEVER}
        self.assertEqual(bad, {})

    def test_a_chased_line_reads_stalled_or_queued(self):
        for t, (line, c) in self.got.items():
            if c:
                self.assertIn(ws_word(line), ("stalled", "queued"), line)

    def test_who_is_chased(self):
        self.assertEqual({t: c for t, (_, c) in self.got.items()}, {"QP": True, "AF": False, "AQ": True, "W": False, "HD": False, "S": True, "M": False})

    def test_the_quiet_active_row_is_shown_as_the_sweep_leaves_it(self):
        self.assertEqual(self.got["AQ"][0], "AQ: 2 Building · stalled")

    def test_held_waiting_and_merged_rows_carry_their_reason(self):
        self.assertEqual(self.got["HD"][0], "HD: 2 Building · hold (Head, waits for the push)")
        self.assertEqual(self.got["W"][0], "W: 2 Building · waiting_on #1602 push")
        self.assertEqual(self.got["M"][0], "M: 6 Merged · done_pending_check")
        self.assertEqual(self.got["AF"][0], "AF: 2 Building · active")

    def test_the_sweep_chases_exactly_the_rows_named_and_the_machine_refuses_none(self):
        res = scheduler.run_once(self.con, self.now, XE)
        self.assertEqual(res["rejected"], 0, res)
        sent = {r[0] for r in self.con.execute("SELECT ticket FROM events WHERE json_extract(event, '$.kind')='CHASE'")}
        self.assertEqual(sent, {t for t, (_, c) in self.got.items() if c})

    def test_each_line_names_the_work_state_stored_after_the_sweep(self):
        scheduler.run_once(self.con, self.now, XE)
        self.assertEqual({t: ws_word(line) for t, (line, _) in self.got.items()}, {t: stored_ws(self.con, t) for t in self.rows})


class QueuedInsideTheTime(unittest.TestCase):
    def test_a_queued_row_inside_the_quiet_time_is_listed_queued_and_not_chased(self):
        t = XT(2)
        con = load({"Q": t})
        self.assertEqual(scheduler.build_activity(con, t.s["stage_since"] + 2 * H - 1), [("Q", "Q: 2 Building · queued", False)])

    def test_a_queued_row_past_the_quiet_time_is_chased(self):
        t = XT(2)
        con = load({"Q": t})
        self.assertEqual([(x[0], x[2]) for x in scheduler.build_activity(con, t.s["stage_since"] + 2 * H)], [("Q", True)])


class TheQuietActiveRowIsChasedAsAStalledRow(unittest.TestCase):
    """Lang F4 (26-11): the quiet active row IS chased in this sweep; the CHASE is written after its STALLED, so the machine (core.mjs CHASE) takes it on a stalled row.
    A CHASE alone on the row while it is still active is refused."""
    def setUp(self):
        self.rows, self.now = rows_one_per_state()
        self.con = load(self.rows)

    def test_stalled_then_chase_in_one_sweep_none_refused(self):
        self.assertEqual(scheduler.run_once(self.con, self.now, XE)["rejected"], 0)
        kinds = [r[0] for r in self.con.execute("SELECT json_extract(event, '$.kind') FROM events WHERE ticket='AQ' ORDER BY rowid")]
        self.assertEqual([k for k in kinds if k in ("STALLED", "CHASE")], ["STALLED", "CHASE"])
        self.assertEqual(stored_ws(self.con, "AQ"), "stalled")

    def test_a_chase_alone_on_the_active_row_is_refused(self):
        got = ledger.submit(self.con, {"ticket": "AQ", "event": {"kind": "CHASE", "scheduler": 1, "since": self.rows["AQ"].s["stage_since"], "stage": 2},
                                       "signed_by": "Scheduler", "order_ref": "f4", "ts": self.now}, XE)
        self.assertEqual((got["status"], got.get("reason")), ("rejected", "a row that is active is never chased"))


class StalledButNotChased(unittest.TestCase):
    """Lang F5 (26-11, M38b): a stage 2 row whose loop 2 is escalated (two chases) and then active again is stalled by the sweep but not chased (scheduler.py:110);
    its line reads stalled, as stored after the sweep, and chased is False."""
    def setUp(self):
        t = XT(2)
        for k in ("STALLED", "CHASE"):
            at(t, 2 * H, "Scheduler", {"kind": k})
        at(t, 4 * H, "Scheduler", {"kind": "CHASE"})
        at(t, 5 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.t, self.now = t, t.s["stage_since"] + 7 * H
        self.con = load({"E": t})

    def test_the_fixture_is_escalated_and_active(self):
        self.assertIsNotNone(self.t.s["loops"]["2"]["escalated"])
        self.assertEqual(work_state_of(self.t.s), "active")
        kinds = [e["event"]["kind"] for e in scheduler.due("E", self.t.s, self.now)]
        self.assertIn("STALLED", kinds)
        self.assertNotIn("CHASE", kinds)

    def test_listed_stalled_and_not_chased(self):
        self.assertEqual(scheduler.build_activity(self.con, self.now), [("E", "E: 2 Building · stalled", False)])

    def test_the_line_names_the_work_state_stored_after_the_sweep_and_no_chase_is_sent(self):
        got = scheduler.build_activity(self.con, self.now)
        res = scheduler.run_once(self.con, self.now, XE)
        self.assertEqual(res["rejected"], 0, res)
        self.assertEqual(ws_word(got[0][1]), stored_ws(self.con, "E"))
        self.assertEqual(self.con.execute("SELECT count(*) FROM events WHERE ticket='E' AND json_extract(event, '$.kind')='CHASE' AND signed_by='Scheduler' AND ts=?", (self.now,)).fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
