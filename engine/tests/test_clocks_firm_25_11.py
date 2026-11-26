"""25-11, Lang's list 3, the findings a document or a firm ruling carries: 3a-5 (RR:133, RR:131, Q13) the machine itself refuses a STALLED or a CHASE before the stage's hours and a second chase before 2 h;
3a-7 (BP:91) a hold pauses the 4-hourly check once; 3a-8 (BP:90) a merged row that waits for its done-check is listed, never chased; 3b-8 (RR:126; INFERRED for RESUME) a signed hold ends with a reason;
3b-10 (Q14, LED:102) an empty ACTIVITY is refused, a late event moves no evidence back and ends no stall; 3b-11 (Q6, DR14) only the setter or the Head replaces or clears a wait, no builder exempts their own row.
The sweep and the machine are asked at the same second, with holds and late evidence.
LIMIT: who the setter is: the role that signed and, for a replacement, the name typed in set_by; an event carries no actor, so (ruling A17, Jarvis 26-11 03:28) only the Head or the Human clears a wait at the door (Jarvis 26-11 08:11), and an FDE who types another name
exempts the row; a wait set by somebody BEFORE they became the builder stays. All checks are for the door: what is in a log already still folds."""
import copy
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, rulesets, scheduler  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import H1, H2, XE, XT  # noqa: E402

H = 3600
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "r"}
PUSH = {"kind": "ACTIVITY", "what": "a push"}
STALLED, CHASE = {"kind": "STALLED"}, {"kind": "CHASE"}
WAIT = {"kind": "SET_WAITING_ON", "target": "#1602 push", "since": 1, "set_by": "Head"}
END = {"kind": "CLEAR_WAITING_ON", "reason": "r"}


def at(t, sec, by, ev):
    """The event, `sec` seconds after the entry to the stage; -> the refusal or None."""
    t.ts = t.s["stage_since"] + int(sec) - 60
    return t.refused(by, dict(ev))


def ok(case, t, sec, by, ev):
    case.assertIsNone(at(t, sec, by, ev), (sec, ev))


def engine(case, stall):
    """A machine on a copy of the gate files with another stall_after_h (None: without the block)."""
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    for g, rs in rulesets.load_all().items():
        rs = copy.deepcopy(rs)
        if g == "BUILDER":
            rs.pop("stall_after_h")
            if stall is not None:
                rs["stall_after_h"] = stall
        (Path(tmp.name) / f"{g}.json").write_text(json.dumps(rs))
    x = XEngine(rulesets_dir=Path(tmp.name))
    case.addCleanup(x.close)
    return x


def fresh(rows):
    con = db.migrate(db.connect(":memory:"))
    for name, t in rows.items():
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": name, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


def in_the_log(case, *events):
    """A ledger whose log already holds the given (hours after entry, role, event), accepted by earlier code; rebuilt. -> the context of the row."""
    t = XT(2)
    con, since = fresh({"T": t}), t.s["stage_since"]
    r = con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    for n, (h, by, ev) in enumerate(events):
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                    ("T", json.dumps(ev), by, f"old-{n}", since + int(h * H), r["rulesets"], "S2", "S2"))
    ledger.rebuild(con, XE)
    return view(ledger.load_state(con, "T"))


class TheHoursAreTheMachines(unittest.TestCase):
    def test_both_are_refused_a_second_before_the_hours_and_accepted_at_them(self):
        for ev in (STALLED, CHASE):
            t = XT(2)
            self.assertIn("2 h", at(t, 2 * H - 1, "Scheduler", ev) or "ACCEPTED")
            ok(self, t, 2 * H, "Scheduler", ev)

    def test_from_the_last_evidence(self):
        t = XT(2)
        ok(self, t, 1 * H, "FDE", PUSH)
        self.assertIn("2 h", at(t, 3 * H - 1, "Scheduler", STALLED) or "ACCEPTED")
        ok(self, t, 3 * H, "Scheduler", STALLED)
        ok(self, t, 3 * H, "Scheduler", CHASE)

    def test_the_hours_on_hold_are_taken_off_once(self):
        for ev in (STALLED, CHASE):
            t = XT(2)
            ok(self, t, 1 * H, "Head", HOLD)
            ok(self, t, 6 * H, "Head", CLEAR)
            self.assertIsNotNone(at(t, 7 * H - 1, "Scheduler", ev))
            ok(self, t, 7 * H, "Scheduler", ev)
            u = XT(2)                                                        # a hold before the evidence is no part of the quiet time
            ok(self, u, 0.5 * H, "Head", HOLD)
            ok(self, u, 1 * H, "Head", CLEAR)
            ok(self, u, 2 * H, "FDE", PUSH)
            self.assertIsNotNone(at(u, 4 * H - 1, "Scheduler", STALLED))
            ok(self, u, 4 * H, "Scheduler", STALLED)

    def test_a_chase_of_a_stalled_row_whose_evidence_is_newer_than_2_h_is_refused(self):
        t = XT(2)
        ok(self, t, 2 * H, "Scheduler", STALLED)
        ok(self, t, 1.5 * H, "FDE", PUSH)                                    # arrives late: the row is still stalled, its quiet time is from 1.5 h
        self.assertEqual(t.s["work_state"], "stalled")
        self.assertIn("2 h", at(t, 3.5 * H - 1, "Scheduler", CHASE) or "ACCEPTED")
        ok(self, t, 3.5 * H, "Scheduler", CHASE)

    def test_a_stage_with_no_hours_in_the_file_never_stalls(self):           # BUILDER.json stall_note
        for step in (1, 3, 4, 5, 6):
            t = XT(step)
            self.assertIn("no quiet time", at(t, 500 * H, "Scheduler", STALLED) or "ACCEPTED", step)

    def test_the_hours_are_the_gate_files(self):
        self.assertEqual(XE.config["stall_after_h"], {"2": 2})
        t = XT(2, engine=engine(self, {"2": 5}))
        for ev in (STALLED, CHASE):
            self.assertIn("5 h", at(t, 5 * H - 1, "Scheduler", ev) or "ACCEPTED")
        ok(self, t, 5 * H, "Scheduler", STALLED)
        ok(self, t, 5 * H, "Scheduler", CHASE)
        self.assertIsNotNone(at(t, 10 * H - 1, "Scheduler", CHASE))          # between two chases: the same hours, as in the sweep
        ok(self, t, 10 * H, "Scheduler", CHASE)
        none = engine(self, None)
        self.assertIsNone(none.config["stall_after_h"])
        self.assertEqual([at(XT(2, engine=none), 500 * H, "Scheduler", ev) is None for ev in (STALLED, CHASE)], [False, False])

    def test_the_earlier_words_still_come_first(self):
        t = XT(2)
        ok(self, t, 60, "Head", HOLD)
        self.assertIn("never stalled", at(t, 9 * H, "Scheduler", STALLED))
        self.assertIn("never chased", at(t, 9 * H, "Scheduler", CHASE))
        a = XT(2)
        ok(self, a, 60, "FDE", PUSH)
        self.assertIn("active is never chased", at(a, 120, "Scheduler", CHASE))

    def test_an_early_one_in_the_log_still_folds(self):
        s = in_the_log(self, (0.1, "Scheduler", STALLED), (0.2, "Scheduler", CHASE), (0.3, "Scheduler", CHASE))
        self.assertEqual((s["work_state"], s["loops"]["2"]["attempts"]), ("stalled", {"_": 2}))


class TheSecondChase(unittest.TestCase):
    def chased(self):
        t = XT(2)
        for ev in (STALLED, CHASE):
            ok(self, t, 2 * H, "Scheduler", ev)
        return t

    def test_two_hours_after_the_first_not_a_second_before(self):
        t = self.chased()
        self.assertIn("last chase", at(t, 4 * H - 1, "Scheduler", CHASE) or "ACCEPTED")
        self.assertIsNone(t.s["loops"]["2"]["escalated"])
        ok(self, t, 4 * H, "Scheduler", CHASE)
        self.assertIsNotNone(t.s["loops"]["2"]["escalated"])

    def test_a_hold_after_the_first_moves_it_by_its_length_and_the_next_one_by_nothing(self):
        t = self.chased()
        ok(self, t, 2.5 * H, "Head", HOLD)
        ok(self, t, 5.5 * H, "Head", CLEAR)
        self.assertIn("last chase", at(t, 7 * H - 1, "Scheduler", CHASE) or "ACCEPTED")
        ok(self, t, 7 * H, "Scheduler", CHASE)
        ok(self, t, 7 * H, "Head", {"kind": "LOOP_RESOLVED", "stage": 2, "reason": "r"})
        self.assertIsNotNone(at(t, 9 * H - 1, "Scheduler", CHASE))
        ok(self, t, 9 * H, "Scheduler", CHASE)

    def test_a_chase_dated_before_the_last_one_is_refused(self):
        t = self.chased()
        self.assertIn("last chase", at(t, 2 * H, "Scheduler", CHASE) or "ACCEPTED")


class TheCheckClock(unittest.TestCase):
    def first(self, t, frm):
        s = t.s["stage_since"]
        return next((n / 60 for n in range(int(frm * 60), 3000) if any(e["event"]["kind"] == "STUCK_CHECK" for e in scheduler.due("T", t.s, s + n * 60))), None)

    def test_a_hold_before_the_check_moves_it_once_and_the_next_is_4_h_after_it(self):
        for step in (4, 5):
            t = XT(step)
            ok(self, t, 360, "Head", HOLD)
            ok(self, t, 3 * H, "Head", CLEAR)
            self.assertEqual(self.first(t, 3), 6.9)
            ok(self, t, 6.9 * H, "Scheduler", {"kind": "STUCK_CHECK"})
            self.assertEqual(self.first(t, 6.9), 10.9)

    def test_two_holds_between_the_checks_are_both_taken_off(self):
        t = XT(4)
        ok(self, t, 4 * H, "Scheduler", {"kind": "STUCK_CHECK"})
        for a, b in ((5, 6), (6.5, 7)):
            ok(self, t, a * H, "Head", HOLD)
            ok(self, t, b * H, "Head", CLEAR)
        self.assertEqual(self.first(t, 7), 9.5)

    def test_a_hold_from_the_stage_before_counts_from_the_entry_only(self):
        t = XT(6)                                                            # DR16: a held row goes down, not up (it went 4, 3, 4): from Ready to merge to In reads
        ok(self, t, 60, "Head", HOLD)
        ok(self, t, 10 * H, "CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual(t.stage, 4)
        ok(self, t, 2 * H, "Head", CLEAR)                                    # 2 h of it were in this visit to stage 4
        self.assertEqual(self.first(t, 2), 6)

    def test_a_check_that_lands_during_a_hold_takes_off_only_the_hold_after_it(self):
        t = XT(4)                                                            # the hold came in between the sweep's read and its write
        ok(self, t, 1 * H, "Head", HOLD)
        ok(self, t, 2 * H, "Scheduler", {"kind": "STUCK_CHECK"})
        ok(self, t, 3 * H, "Head", CLEAR)
        self.assertEqual(self.first(t, 3), 6)      # moved with 3.5 (Wanda 26-11 09:53): was self.assertEqual(self.first(t, 3), 7) (4 h of stage age at 6 h: the 1 h held before the check and the 1 h after it are both off)
        ok(self, t, 6 * H, "Scheduler", {"kind": "STUCK_CHECK"})
        self.assertEqual(self.first(t, 6), 10)      # moved with 3.5 (Wanda 26-11 09:53): the next at 8 h of stage age

    def test_leaving_the_stage_clears_it(self):
        t = XT(4)
        ok(self, t, 60, "Head", HOLD)
        ok(self, t, 3 * H, "Head", CLEAR)
        self.assertIn("paused_since_check", t.s["flags"])
        ok(self, t, 4 * H, "CI", {"kind": "CHECK_RED", "name": "nocards", "head": H1, "cause": "x"})
        self.assertEqual((t.stage, "paused_since_check" in t.s["flags"], "holds" in t.s["flags"]), (3, False, False))

    def test_every_check_in_a_live_sweep_is_written(self):
        t = XT(4)
        con, s, seen = fresh({"T": t}), t.s["stage_since"], []
        for q in range(1, 22):
            for h, by, ev in ((1, "Head", HOLD), (4, "Head", CLEAR), (9, "Head", HOLD), (11, "Head", CLEAR)):
                if h == q:
                    self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"e{q}", "ts": s + q * H}, XE)["status"], "accepted")
            scheduler.run_once(con, s + q * H, XE)
            n = con.execute("SELECT count(*) FROM events WHERE json_extract(event,'$.kind')='STUCK_CHECK'").fetchone()[0]
            if n > len(seen):
                seen.append(q)
        self.assertEqual(seen, [7, 13, 17, 21])                              # 4+3 held; +4+2 held; +4; +4


class TheReport(unittest.TestCase):
    def test_a_merged_row_that_waits_for_its_done_check_is_listed_and_never_chased(self):
        held, done = XT(7), XT(8)
        held.do("Head", HOLD)
        con = fresh({"B": XT(2), "D": XT(7), "H": held, "R": done, "F": XT(4)})
        now = con.execute("SELECT max(state_since) FROM tickets").fetchone()[0] + 900 * H
        got = scheduler.build_activity(con, now)
        self.assertEqual([(t, c) for t, _, c in got], [("B", True), ("D", False)])
        self.assertEqual(got[1][1], "D: 6 Merged · done_pending_check")

    def test_after_its_done_check_it_is_not_listed(self):
        t = XT(7)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        self.assertEqual((t.stage, scheduler.build_activity(fresh({"D": t}), t.ts + H)), (6, []))


class TheSignedHold(unittest.TestCase):
    def test_a_signed_hold_is_not_resumed_or_cleared_without_a_reason(self):
        for by in ("Head", "Human"):
            for ev in ({"kind": "RESUME"}, {"kind": "RESUME", "reason": None}, {"kind": "RESUME", "reason": " "}, {"kind": "CLEAR_HOLD", "reason": ""}, {"kind": "CLEAR_HOLD", "reason": "  "}):
                t = XT(2)
                ok(self, t, 60, by, HOLD)
                self.assertIn("reason", at(t, 120, "Head", ev) or "ACCEPTED", ev)
                self.assertEqual(t.s["work_state"], "hold")
        ok(self, t, 120, "Head", {"kind": "RESUME", "reason": "the push landed"})
        self.assertIsNone(t.s["held"])

    def test_a_bare_hold_is_resumed_as_before(self):
        t = XT(2)
        ok(self, t, 60, "Head", {"kind": "HOLD", "reason": "x"})
        ok(self, t, 120, "Head", {"kind": "RESUME"})

    def test_one_in_the_log_still_folds(self):
        for end in ({"kind": "RESUME"}, {"kind": "CLEAR_HOLD", "reason": ""}):
            self.assertIsNone(in_the_log(self, (0.1, "Head", HOLD), (0.2, "Head", end))["held"], end)


class Activity(unittest.TestCase):
    def test_with_nothing_in_it_it_is_refused_and_ends_no_stall(self):
        for what in ("", "  ", False, 0, []):
            t = XT(2)
            ok(self, t, 2 * H, "Scheduler", STALLED)
            for by in ("FDE", "CI", "Head"):
                self.assertIn("what", at(t, 3 * H, by, {"kind": "ACTIVITY", "what": what}) or "ACCEPTED", (by, what))
            self.assertEqual((t.s["work_state"], t.s["evidence_ts"]), ("stalled", None))
        ok(self, t, 3 * H, "CI", PUSH)
        self.assertEqual(t.s["work_state"], "active")

    def test_one_in_the_log_still_folds(self):
        self.assertEqual(in_the_log(self, (0.1, "FDE", {"kind": "ACTIVITY", "what": ""}))["work_state"], "active")


class LateEvidence(unittest.TestCase):
    def test_no_kind_of_late_evidence_moves_it_back_or_ends_the_stall(self):
        for by, ev in (("FDE", PUSH), ("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1, "size": 1}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H1})):
            t = XT(2)
            ok(self, t, 5 * H, "FDE", PUSH)
            ok(self, t, 8 * H, "Scheduler", STALLED)
            was = {k: t.s[k] for k in ("evidence_ts", "evidence_at", "work_state", "work_state_since")}
            for h in (1, 4.9, 5):
                at(t, h * H, by, ev)
                self.assertEqual({k: t.s[k] for k in was}, was, (h, ev))

    def test_a_line_dated_between_the_evidence_and_the_stall_is_the_newer_evidence_and_ends_no_stall(self):
        t = XT(2)
        s = t.s["stage_since"]
        ok(self, t, 5 * H, "FDE", PUSH)
        ok(self, t, 8 * H, "Scheduler", STALLED)
        ok(self, t, 7 * H, "FDE", PUSH)
        self.assertEqual((t.s["evidence_ts"] - s, t.s["work_state"]), (7 * H, "stalled"))
        self.assertEqual(t.s["evidence_at"], 7 * H)
        ok(self, t, 8 * H, "FDE", PUSH)                                      # of the second of the stall: not late
        self.assertEqual((t.s["evidence_ts"] - s, t.s["work_state"]), (8 * H, "active"))

    def test_with_no_evidence_yet_a_line_dated_before_the_stall_or_the_entry_ends_no_stall(self):
        for h in (1, -1):
            t = XT(2)
            ok(self, t, 2 * H, "Scheduler", STALLED)
            ok(self, t, h * H, "FDE", PUSH)
            self.assertEqual(t.s["work_state"], "stalled", h)

    def test_a_second_stalled_does_not_make_a_line_after_the_first_one_late(self):
        t = XT(2)
        ok(self, t, 2 * H, "Scheduler", STALLED)
        ok(self, t, 4 * H, "Scheduler", STALLED)
        ok(self, t, 3 * H, "FDE", PUSH)
        self.assertEqual(t.s["work_state"], "active")

    def test_the_hours_on_hold_after_a_late_line_are_still_taken_off(self):
        t = XT(2)
        s = t.s["stage_since"]
        ok(self, t, 1 * H, "FDE", PUSH)
        ok(self, t, 2 * H, "Head", HOLD)
        ok(self, t, 5 * H, "Head", CLEAR)
        for h, held in ((0.5, 3), (1.5, 3), (3, 2), (4.5, 0.5), (5, 0)):
            u = copy.copy(t)
            ok(self, u, h * H, "FDE", PUSH)
            last = max(h, 1)
            self.assertEqual(scheduler.quiet_for(u.s, s + 6 * H), int((6 - last - held) * H), h)

    def test_a_line_dated_before_the_entry_takes_off_only_the_hold_of_this_visit(self):
        t = XT(3)                                                            # DR16: a held row goes down, not up (it went 1 to 2)
        ok(self, t, 60, "Head", HOLD)
        ok(self, t, 10 * H, "CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual(t.stage, 2)
        s = t.s["stage_since"]
        ok(self, t, 600, "Head", CLEAR)
        ok(self, t, -H, "FDE", PUSH)
        self.assertEqual(scheduler.quiet_for(t.s, s + H), H - 600)

    def test_evidence_while_held_counts_the_hold_from_it(self):
        t = XT(2)
        s = t.s["stage_since"]
        ok(self, t, 1 * H, "Head", HOLD)
        ok(self, t, 3 * H, "FDE", PUSH)
        ok(self, t, 4 * H, "Head", CLEAR)
        self.assertEqual(scheduler.quiet_for(t.s, s + 5 * H), H)
        ok(self, t, 5 * H, "FDE", PUSH)
        self.assertNotIn("paused_since_evidence", t.s["flags"])              # no hold since: no entry, as a row stored before this


class TheWait(unittest.TestCase):
    def wait(self, by, name, target="x"):
        return dict(WAIT, set_by=name, target=target)

    def test_who_replaces_and_who_clears_by_who_set_it(self):
        people = {"Head": "Head", "Human": "Human", "Product Manager": "pm-1", "FDE": "fde-2"}
        for setter, name in people.items():
            for other, oname in people.items():
                for verb in ("replace", "clear"):
                    t = XT(2)
                    ok(self, t, 60, setter, self.wait(setter, name, "first"))
                    got = at(t, 120, other, self.wait(other, oname, "second") if verb == "replace" else END)
                    allowed = other in (setter, "Head") if verb == "replace" else other in ("Head", "Human")  # moved with A17 (Jarvis 26-11 03:28): was other in (setter, "Head") for a clear too; moved with A17 Human (Jarvis 26-11 08:11): was other == "Head"
                    self.assertEqual(got is None, allowed, (setter, other, verb, got))
                    if not allowed and verb == "replace":
                        self.assertIn(f"only {setter}", got)
                    if not allowed and verb == "clear":  # moved with A17 (Jarvis 26-11 03:28): was assertIn(f"only {setter}", got)
                        self.assertEqual(got, f"a clear names no person: only the Head or the Human clears a wait ({setter}, {name} set it and asks the Head)")  # moved with A17 Human (Jarvis 26-11 08:11): was "only the Head clears a wait"
                    self.assertEqual((t.s["waiting_on"] or {}).get("target"), "first" if not allowed else "second" if verb == "replace" else None)

    def test_another_name_of_the_same_role_does_not_replace_it(self):
        t = XT(2)
        ok(self, t, 60, "FDE", self.wait("FDE", "fde-2"))
        self.assertIn("fde-2", at(t, 120, "FDE", self.wait("FDE", "fde-3")) or "ACCEPTED")
        ok(self, t, 180, "FDE", self.wait("FDE", " FDE-2", "y"))             # the same name, typed another way

    def test_the_builder_sets_no_wait_on_their_own_row(self):
        for step in (2, 3, 4):
            for by, name in (("FDE", "fde-9"), ("FDE", " FDE-9 "), ("Product Manager", "fde-9")):
                t = XT(step)
                self.assertIn("builder", at(t, 60, by, self.wait(by, name)) or "ACCEPTED", (step, by, name))
        for by in ("Head", "Human"):                                         # signed by the Head or the Human it is theirs
            ok(self, XT(2), 60, by, self.wait(by, "fde-9"))
        ok(self, XT(1), 60, "FDE", self.wait("FDE", "fde-9"))                # no builder yet: nobody's own row

    def test_one_in_the_log_still_folds(self):
        s = in_the_log(self, (0.1, "Head", WAIT), (0.2, "FDE", self.wait("FDE", "fde-9", "lunch")))
        self.assertEqual(s["waiting_on"]["target"], "lunch")
        self.assertIsNone(in_the_log(self, (0.1, "Head", WAIT), (0.2, "FDE", END))["waiting_on"])


class TheSweepAndTheMachine(unittest.TestCase):
    """The rule is written twice (scheduler.stalled_and_chase asks first, core.mjs at the write): asked at the same second they must agree, and both with the rule worked out from the events alone."""

    def stream(self, seed):
        """A build with holds, waits, evidence and late evidence at random seconds, swept now and then. -> yields (ticket, now, oracle of the quiet seconds or None when held)."""
        r = random.Random(seed)
        t = XT(2)
        s, now, holds, ev = t.s["stage_since"], 0, [], None
        for _ in range(25):
            now += r.choice([1, 59, 600, 1800, 3599, 3600, 7200])
            what = r.choice(["hold", "clear", "push", "late", "late", "wait", "end", "sweep", "sweep", "resolve"])
            held = bool(holds) and holds[-1][1] is None
            if what == "hold" and at(t, now, "Head", HOLD) is None:
                holds.append([now, None])
            elif what == "clear" and at(t, now, "Head", CLEAR) is None:
                holds[-1][1] = now
            elif what in ("push", "late"):
                when = now if what == "push" else r.randint(-600, now)
                if at(t, when, "FDE", PUSH) is None:
                    ev = when if ev is None else max(ev, when)
            elif what == "wait":
                at(t, now, "Head", WAIT)
            elif what == "end":
                at(t, now, "Head", END)
            elif what == "resolve":
                at(t, now, "Head", {"kind": "LOOP_RESOLVED", "stage": 2, "reason": "r"})
            elif what == "sweep":
                for e in scheduler.due("T", t.s, s + now):
                    if e["event"]["kind"] in ("STALLED", "CHASE"):
                        self.assertIsNone(at(t, now, "Scheduler", e["event"]), (seed, now, e["event"]["kind"]))
            held = bool(holds) and holds[-1][1] is None
            frm = max(0, ev or 0)
            quiet = None if held else now - frm - sum(max(0, b - max(a, frm)) for a, b in holds)
            yield t, now, quiet

    def asked(self, t, now):
        """What the machine takes at that second: STALLED, then CHASE, on a copy."""
        u, got = copy.copy(t), []
        u.log = list(t.log)
        for ev in (STALLED, CHASE):
            if at(u, now, "Scheduler", ev) is None:
                got.append(ev["kind"])
        return got

    def test_they_agree_at_the_same_second_and_with_the_events(self):
        said = {"STALLED": 0, "CHASE": 0, "none": 0}
        for seed in range(25):
            for t, now, quiet in self.stream(seed):
                if t.stage != 2:
                    break
                s = t.s["stage_since"]
                if quiet is not None:
                    self.assertEqual(scheduler.quiet_for(t.s, s + now), quiet, (seed, now))
                probes = {now, now + 1}
                if quiet is not None and quiet < 2 * H:
                    probes |= {now + 2 * H - quiet - 1, now + 2 * H - quiet}
                last = t.s["flags"].get("last_chase_ts")
                if last:
                    gap = last - s + 2 * H + t.s["flags"].get("paused_since_chase", 0)
                    probes |= {x for x in (gap - 1, gap) if x >= now}
                for p in sorted(probes):
                    sent = [e["event"]["kind"] for e in scheduler.stalled_and_chase("T", t.s, s + p)] if quiet is not None else []
                    takes = self.asked(t, p)
                    if t.s["work_state"] == "stalled":
                        takes = [k for k in takes if k != "STALLED"]           # the sweep says it once
                    if (t.s["loops"].get("2") or {}).get("escalated"):
                        takes = [k for k in takes if k != "CHASE"]             # the Head has it: the sweep sends no more (the machine would count an overrun)
                    self.assertEqual(sent, takes, (seed, p, t.s["work_state"], quiet))
                    for k in sent or ["none"]:
                        said[k] += 1
        self.assertTrue(all(n > 60 for n in said.values()), said)

    def test_a_live_sweep_has_nothing_refused(self):
        sent = 0
        for seed in range(12):
            r = random.Random(1000 + seed)
            rows = {f"R{step}": XT(step) for step in (1, 2, 3, 4, 5, 7)}
            rows["S2"] = XT(2)
            con = fresh(rows)
            now = max(t.ts for t in rows.values())
            for n in range(40):
                now += r.choice([60, 1800, 3600, 3600])
                name = r.choice(list(rows))
                by, ev = r.choice([("Head", HOLD), ("Head", CLEAR), ("Head", WAIT), ("Head", END), ("FDE", PUSH), ("FDE", PUSH), ("Head", {"kind": "RESUME", "reason": "r"}),
                                   ("CI", {"kind": "PR_OPENED", "pr": 9, "head": H1, "size": 9}), ("CI", {"kind": "PR_CLOSED_UNMERGED"})])
                ledger.submit(con, {"ticket": name, "event": ev, "signed_by": by, "order_ref": f"x{n}", "ts": now - (r.choice([0, 0, 600, 5400, 9000]) if ev is PUSH else 0)}, XE)
                res = scheduler.run_once(con, now, XE)
                why = [x[0] for x in con.execute("SELECT reason FROM rejected ORDER BY id DESC LIMIT ?", (res["rejected"],))] if res["rejected"] else []
                self.assertEqual((res["rejected"], res["duplicate"]), (0, 0), (seed, n, why))
                sent += res["accepted"]
            before = [tuple(x) for x in con.execute("SELECT * FROM tickets ORDER BY ticket")]
            ledger.rebuild(con, XE)                                            # and the log folds to the same table
            self.assertEqual([tuple(x) for x in con.execute("SELECT * FROM tickets ORDER BY ticket")], before)
        self.assertGreater(sent, 200)


if __name__ == "__main__":
    unittest.main()
