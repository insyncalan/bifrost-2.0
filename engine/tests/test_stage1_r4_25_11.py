"""25-11 12:47, ALAN (M20967, M20971), answer R4, FINAL: "escalate to Wanda by LS:190's hours, a line, no hold". It replaces Q17 ("not at all: cap null", Jarvis) for the row; the loop of stage 1 keeps cap null, its count holds and
escalates nothing. Read for it, in this tree: looped-stages document (the 203 line copy, 'cycle 24-11-26.md') section 11, the row of stage 1 (line 191 of this copy; 190 is the row of stage 0, whose hours are the same): "if no activity
after 0 hours (first noticed on hourly run) ... if still no activity after +2 ... if still no activity after +2: escalate"; its header: "action = if still there after 2 hours; 4 hours"; line 47 "there is an escalation: Wanda";
line 167 "all escalations go to Wanda. Stage 1: 'There is an escalation - Wanda'"; build plan line 93 (3.11): "still none after +2 h reassigns, still none after another +2 h escalates".
READING 1: 0 + 2 + 2 = 4 h (BUILDER.json timers.stage1_escalate_after_h), from the entry to the stage, at the first sweep at or after it: the hours of stage 3, "Hour 0 / +2 / +4", are from the entry too. Not from the first notice (it is not recorded;
the two differ by one hourly run) and not 2 h from an assignment (a row with an owner escalates as well: the words say activity, and each step follows the assign).
READING 2: "no activity": evidence of this visit (3.8's quiet clock) starts the 4 h again; what is dated after the sweep does not count. A hold pauses the 4 h (as every clock). A row that waits is exempt (note b, 3.13) and its wait pauses
nothing (as 3.1 and 3.8): when it is over the 4 h may be over too and the next sweep says it.
READING 3: once for each stay at stage 1 (as 3.1); the line stays on the row, activity or not, until it leaves the stage.
READING 4: it is a line, not a hold: it is listed with the escalations (Wanda sees them all), blocked_by and the loops say nothing of it, and it is not one of the rows the circuit breaker (item 6, OFF) counts: a queue does not pause the sweep.
NOT built (not in the answer, section 11 is not confirmed): the assign and the reassign of 3.11 and its "all leads at 10 or more escalates" at once. The hours are for the door only: what is in a log folds."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, rulesets, scheduler  # noqa: E402
from bifrost.common import CONFIG  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
K = "READY_ESCALATED"
ESC = {"kind": K}
PUSH = {"kind": "ACTIVITY", "what": "a build line"}
WAIT = {"kind": "SET_WAITING_ON", "target": "#1602", "since": 1, "set_by": "Head"}
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}
ASSIGN = {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"}


def stay(l):
    return l.s["stage_since"]


def do(l, h, by, ev):
    """The event h hours after the entry to the stage; -> the refusal or None."""
    l.ts = stay(l) + int(h * H) - 60
    return l.do(by, dict(ev))


def sweep(l, h, since=None, x=XE):
    return scheduler.run_once(l.con, (stay(l) if since is None else since) + int(h * H), x)


def said(l):
    return [(json.loads(r["event"]), r["ts"]) for r in l.con.execute("SELECT event, ts FROM events WHERE signed_by='Scheduler' ORDER BY seq") if json.loads(r["event"])["kind"] == K]


def wanda(l):
    return [e for e in readapi.escalations(l.con) if e["kind"] == "ready"]


def files(case, **timers):
    """A folder of the gate files with other timers (None takes the name out)."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    for g, rs in rulesets.load_all().items():
        rs = copy.deepcopy(rs)
        if g == "BUILDER":
            for k, v in timers.items():
                if v is None:
                    rs["timers"].pop(k, None)
                else:
                    rs["timers"][k] = v
        (Path(tmp.name) / f"{g}.json").write_text(json.dumps(rs))
    return Path(tmp.name)


class TheSweep(unittest.TestCase):
    def test_at_4_h_and_not_a_second_before_once_in_a_stay(self):
        l = L(1)
        e = stay(l)
        scheduler.run_once(l.con, e + 4 * H - 1, XE)
        self.assertEqual(said(l), [])
        got = scheduler.run_once(l.con, e + 4 * H, XE)
        self.assertEqual((len(said(l)), got["rejected"]), (1, 0))
        ev, ts = said(l)[0]
        self.assertEqual((ts, ev["hours"], ev["since"], ev["stage"], ev["scheduler"]), (e + 4 * H, 4, e, 1, 1))
        for h in (4, 5, 8, 30):
            got = sweep(l, h)
            self.assertEqual((got["rejected"], got["duplicate"]), (0, 0))     # not sent again, not only refused
        self.assertEqual(len(said(l)), 1)
        self.assertTrue(l.rebuilt_equal())

    def test_a_late_sweep_says_it_at_once(self):
        l = L(1)
        sweep(l, 11)
        self.assertEqual([ev["hours"] for ev, _ in said(l)], [11])

    def test_the_count_of_3_2_goes_out_as_before(self):
        l = L(1)
        sweep(l, 4)
        kinds = [json.loads(r[0])["kind"] for r in l.con.execute("SELECT event FROM events WHERE signed_by='Scheduler' ORDER BY seq")]
        self.assertEqual(kinds, ["BALANCE_COUNT", K])

    def test_no_other_stage_says_it(self):
        for step in (0, 2, 3, 4, 5, 6, 7, 8):
            t = XT(step)
            self.assertNotIn(K, [e["event"]["kind"] for e in scheduler.due("T", t.s, t.s["stage_since"] + 50 * H)], step)

    def test_an_owner_without_activity_is_no_reason_to_be_silent(self):      # READING 1
        l = L(1)
        do(l, 1, "Head", {"kind": "OWNER_SET", "owner": "cap"})
        sweep(l, 4)
        self.assertEqual(len(said(l)), 1)

    def test_a_new_stay_starts_again(self):
        l = L(1)
        sweep(l, 4)
        self.assertIsNone(do(l, 5, "Head", ASSIGN))
        self.assertIsNone(do(l, 0.1, "Head", {"kind": "BUILDER_RELEASED", "reason": "r"}))
        self.assertEqual((l.s["stage"], wanda(l)), (1, []))
        e = stay(l)
        scheduler.run_once(l.con, e + 4 * H - 1, XE)
        self.assertEqual(len(said(l)), 1)
        scheduler.run_once(l.con, e + 4 * H, XE)
        self.assertEqual((len(said(l)), len(wanda(l))), (2, 1))
        self.assertTrue(l.rebuilt_equal())

    def test_activity_starts_the_4_h_again(self):      # READING 2
        l = L(1)
        e = stay(l)
        do(l, 3, "FDE", PUSH)
        ev = l.s["evidence_ts"]
        scheduler.run_once(l.con, e + 4 * H, XE)
        scheduler.run_once(l.con, ev + 4 * H - 1, XE)
        self.assertEqual(said(l), [])
        scheduler.run_once(l.con, ev + 4 * H, XE)
        self.assertEqual([x["hours"] for x, _ in said(l)], [4])

    def test_evidence_dated_after_the_sweep_does_not_count(self):
        l = L(1)
        do(l, 9, "FDE", PUSH)
        sweep(l, 4)
        self.assertEqual(len(said(l)), 1)

    def test_a_hold_pauses_it_and_nothing_goes_out_on_hold(self):
        l = L(1)
        e = stay(l)
        do(l, 1, "Head", HOLD)
        sweep(l, 5)
        self.assertEqual(said(l), [])
        do(l, 6, "Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        scheduler.run_once(l.con, e + 9 * H - 1, XE)
        self.assertEqual(said(l), [])
        got = scheduler.run_once(l.con, e + 9 * H, XE)
        self.assertEqual(([x["hours"] for x, _ in said(l)], got["rejected"]), ([4], 0))

    def test_a_wait_is_exempt_and_pauses_nothing(self):      # READING 2
        l = L(1)
        do(l, 1, "Head", WAIT)
        got = sweep(l, 6)
        self.assertEqual((said(l), got["rejected"]), ([], 0))
        do(l, 7, "Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        sweep(l, 7.5)
        self.assertEqual([x["hours"] for x, _ in said(l)], [7])

    def test_a_closed_row_is_not_told(self):
        l = L(1)
        do(l, 1, "Head", CLOSE)
        sweep(l, 9)
        self.assertEqual(said(l), [])

    def test_a_pinned_row_is_told(self):
        l = L(1)
        do(l, 1, "Head", {"kind": "PIN", "reason": "r", "expires": stay(l) + 99 * H})
        sweep(l, 4)
        self.assertEqual(len(said(l)), 1)

    def test_activity_that_lands_between_the_read_and_the_write(self):
        l = L(1)
        e = stay(l)
        l.ts = e + 4 * H - 120

        def late():
            if not l.s.get("evidence_ts"):
                l.do("FDE", dict(PUSH))
        scheduler.run_once(l.con, e + 4 * H, XE, between=late)
        self.assertEqual((said(l), wanda(l)), ([], []))
        self.assertIn("4 h", l.con.execute("SELECT reason FROM rejected").fetchone()[0])
        ev = l.s["evidence_ts"]
        scheduler.run_once(l.con, ev + 4 * H, XE)                             # the same order, told when it is due
        self.assertEqual(len(said(l)), 1)

    def test_an_imported_row_is_told_and_stays_imported(self):
        l, t = L(1), XT()
        con = db.migrate(db.connect())
        for n, (by, ev) in enumerate((("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": "x"}), ("Head", {"kind": "MIGRATED", "row": 7, "legacy": {"stage": 1}, "source": "x"}))):
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"m{n}", "ts": t.ts + n}, XE)["status"], "accepted")
        l.con = con
        self.assertEqual((l.s["stage"], bool(l.s["legacy"])), (1, True))
        sweep(l, 4)
        self.assertEqual((len(said(l)), l.s["stage"], bool(l.s["legacy"])), (1, 1, True))
        self.assertTrue(l.rebuilt_equal())


class ALineAndNoHold(unittest.TestCase):
    def test_the_row_shows_it_and_wanda_is_told(self):
        l = L(1)
        before = l.s
        sweep(l, 4)
        at = stay(l) + 4 * H
        self.assertEqual(l.s["flags"]["ready_escalated"], {"to": "wanda", "since": at, "hours": 4})
        self.assertEqual(readapi.ticket(l.con, "T")["ready_escalated"], {"to": "wanda", "since": at, "hours": 4})
        self.assertEqual([(e["ticket"], e["to"], e["visible_to"], e["since_ts"], e["loop_stage"]) for e in wanda(l)], [("T", "wanda", ["wanda"], at, None)])
        for word in ("4 h", "Ready to build", "no builder", "no activity", "nothing holds"):
            self.assertIn(word, wanda(l)[0]["why"])
        text = [x for _, _, x in scheduler.report_lines(l.con) if "wanda" in x]
        self.assertEqual(len(text), 1)
        for word in ("ticket T: 4 h in Ready to build", "no builder", "no activity", "ESCALATE to wanda", "nothing holds"):
            self.assertIn(word, text[0])
        self.assertIn("escalated to wanda", scheduler.state_line("T", l.s))
        self.assertNotIn("escalated", scheduler.state_line("T", before))
        self.assertIsNone(readapi.ticket(L(1).con, "T")["ready_escalated"])

    def test_nothing_holds_the_row(self):
        l = L(1)
        before = l.s
        sweep(l, 4)
        for k in ("blocked_by", "stage", "stage_since", "work_state", "held", "last_ts", "evidence_ts", "owner"):
            self.assertEqual(l.s[k], before[k], k)
        self.assertIsNone(l.s["loops"]["1"]["escalated"])
        self.assertEqual(l.s["loops"]["1"]["attempts"], {"_": 1})             # the 3.2 count; the line is not counted
        self.assertIsNone(do(l, 5, "Head", ASSIGN))
        self.assertEqual((l.s["stage"], l.s["blocked_by"]), (2, XT(2).s["blocked_by"]))
        self.assertNotIn("ready_escalated", l.s["flags"])
        self.assertEqual((wanda(l), readapi.ticket(l.con, "T")["ready_escalated"]), ([], None))
        self.assertTrue(l.rebuilt_equal())

    def test_it_stays_until_the_row_leaves_the_stage(self):      # READING 3
        l = L(1)
        sweep(l, 4)
        do(l, 5, "FDE", PUSH)
        do(l, 6, "Head", WAIT)
        do(l, 7, "Head", HOLD)
        sweep(l, 30)
        self.assertEqual((len(wanda(l)), len(said(l))), (1, 1))
        do(l, 31, "FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        do(l, 32, "Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        self.assertEqual((l.s["stage"], wanda(l)), (0, []))
        self.assertTrue(l.rebuilt_equal())

    def test_a_closed_row_is_not_listed(self):
        l = L(1)
        sweep(l, 4)
        do(l, 5, "Head", CLOSE)
        self.assertEqual(wanda(l), [])
        self.assertIsNone(readapi.ticket(l.con, "T")["ready_escalated"])
        do(l, 6, "Head", {"kind": "REOPEN"})
        self.assertEqual(len(wanda(l)), 1)

    def test_the_breaker_does_not_count_it(self):      # READING 4
        l = L(1)
        sweep(l, 4)
        self.assertEqual(len(wanda(l)), 1)
        self.assertEqual(scheduler.breaker_rows(l.con, stay(l) + 4 * H, 24), {})


class TheDoor(unittest.TestCase):
    def at(self, t, h, by="Scheduler", sec=0):
        t.ts = t.s["stage_since"] + int(h * H) - 60 + sec
        return t.refused(by, dict(ESC)) or "ACCEPTED"

    def test_the_hours_are_the_machines_too(self):
        t = XT(1)
        self.assertIn("less than 4 h", self.at(t, 4, sec=-1))
        self.assertEqual(self.at(t, 4), "ACCEPTED")
        self.assertIn("already", self.at(t, 9))

    def test_only_at_stage_1(self):
        for step in (0, 2, 3, 5, 8):
            self.assertIn("Ready to build", self.at(XT(step), 40), step)

    def test_never_on_hold_or_in_a_wait(self):
        t, u = XT(1), XT(1)
        t.do("Head", dict(HOLD))
        u.do("Head", dict(WAIT))
        self.assertIn("hold", self.at(t, 40))
        self.assertIn("waits", self.at(u, 40))

    def test_signed_by_the_scheduler_alone(self):
        for by in ("Head", "Human", "CI", "FDE", "Product Manager", "wanda"):
            self.assertIn("may be signed by", self.at(XT(1), 9, by), by)

    def test_the_machine_and_the_sweep_agree_at_every_second_around(self):
        for h, sec in ((4, -1), (4, 0), (4, 1), (7, -1), (7, 0), (7, 1)):
            for push in (False, True):
                t = XT(1)
                if push:
                    t.ts = t.s["stage_since"] + 3 * H - 60
                    t.do("FDE", dict(PUSH))
                now = t.s["stage_since"] + h * H + sec
                owed = K in [e["event"]["kind"] for e in scheduler.due("T", t.s, now)]
                self.assertEqual(self.at(t, h, sec=sec) == "ACCEPTED", owed, (h, sec, push))

    def test_an_old_log_folds(self):
        t = XT(1)
        s = view(XE.decide(t._st, "Scheduler", dict(ESC), t.s["stage_since"] + 1, fold=True))
        self.assertEqual(s["flags"]["ready_escalated"], {"to": "wanda", "since": t.s["stage_since"] + 1, "hours": 0})
        again = XE.decide(XE.decide(t._st, "Scheduler", dict(ESC), t.ts + 9, fold=True), "Scheduler", dict(ESC), t.ts + 99, fold=True)
        self.assertEqual(view(again)["flags"]["ready_escalated"]["since"], t.ts + 9)      # the first of the stay
        for step in (0, 2):                                                   # today's rules have the row elsewhere: nothing is shown there
            u = XT(step)
            s = view(XE.decide(u._st, "Scheduler", dict(ESC), u.ts + 9, fold=True))
            self.assertEqual((s["stage"], s["flags"].get("ready_escalated")), (u.stage, None))
            self.assertIsNone(s["flags"].get("unread"))


class TheHours(unittest.TestCase):
    def test_they_are_the_gate_files(self):
        self.assertEqual((XE.config["timers"]["stage1_escalate_after_h"], scheduler.file_timers()["stage1_escalate_after_h"], CONFIG["timers"]["stage1_escalate_after_h"]), (4, 4, 4))
        d = files(self, stage1_escalate_after_h=7)
        x = XEngine(rulesets_dir=d)
        self.addCleanup(x.close)
        l = L(1)
        with mock.patch.object(rulesets, "RULESETS", d):
            self.assertEqual((sweep(l, 4, x=x)["rejected"], said(l)), (0, []))
            got = sweep(l, 7, x=x)
        self.assertEqual((len(said(l)), got["rejected"]), (1, 0))
        t = XT(1, engine=x)
        t.ts = t.s["stage_since"] + 7 * H - 61
        self.assertIn("less than 7 h", t.refused("Scheduler", dict(ESC)) or "ACCEPTED")

    def test_a_file_without_the_name_has_the_fallback_at_both_doors(self):
        d = files(self, stage1_escalate_after_h=None)
        x = XEngine(rulesets_dir=d)
        self.addCleanup(x.close)
        self.assertEqual(x.config["timers"]["stage1_escalate_after_h"], 4)
        self.assertEqual(x.config["timers"]["check_every_h"], 4)
        l = L(1)
        with mock.patch.object(rulesets, "RULESETS", d):
            got = sweep(l, 4, x=x)
        self.assertEqual((len(said(l)), got["rejected"]), (1, 0))

    def test_the_loop_of_stage_1_still_has_no_cap(self):
        lp = rulesets.load_all()["BUILDER"]["loop"]
        self.assertEqual((lp["cap"], lp["escalate_to"], lp["counts"]), (None, None, ["BALANCE_COUNT"]))
        self.assertNotIn("never escalated", lp["action"])                     # its words say what the answer says
        self.assertIn("wanda", lp["action"])


if __name__ == "__main__":
    unittest.main()
