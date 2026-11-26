"""Plan items 3.12 and 3.3, second version (rulings of 25-11, all provisional until the Human: 11, the twelve of 01:30, S2 S3 S4 S7, R-A R-B R-C; S1, S5, S6 and section 11 are NOT built). Stage 2 only. A sweep
first decides (run_once), then takes the logs that are due (collect_logs, signed CI): a decision never rests on a log of its own sweep. Two zero logs, 3 h of building apart, stop a build at 6 h; movement, evidence
since the first log, a hold, a wait, a pin, a live PR or a return in the last 24 h do not; a missing pair is 'not checked'. The machine asks the whole rule again at the write.
Lang's 94 cases (312-v4) run on this through an adapter outside this tree. LIMIT: what looks at GitHub (`look`) is not built; an empty branch that does not move is a zero log."""
import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, rulesets, scheduler  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

H = 3600
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0}
MOVES = ({"branch_exists": True}, {"commits_since_last": 1}, {"lines_added": 1}, {"lines_removed": 1}, {"pr_number": 2100}, {"tests_run": 1})


def log(t, n, h, **over):
    t.ts = t.s["stage_since"] + round(h * H) - 60                                # do() adds 60 s: the event is at the hour exactly
    t.do("CI", dict(ZERO, kind="BUILD_LOG", branch_ts=over.pop("branch_ts", None), **over))
    return t


def built(one=2, two=5, over1=None, over2=None):
    t = XT(2)
    if one is not None:
        log(t, 1, one, **(over1 or {}))
    if two is not None:
        log(t, 2, two, **(over2 or {}))
    return t


KINDS = ("STAGE_RETURN", "BUILD_NOT_CHECKED", "BUILD_STAYS", "BUILD_KEPT", "BUILDER_RELEASED")


def six(t, h=6):
    """The decision due at `h` hours: (kind, why, line or reason)."""
    return [(e["event"]["kind"], e["event"].get("why") or e["event"].get("line") or e["event"].get("reason")) for e in scheduler.due("T", t.s, t.s["stage_since"] + round(h * H)) if e["event"]["kind"] in KINDS]


def kinds(t, h=6):
    return [k for k, _ in six(t, h)]


def stop(t, h=6):
    t.ts = t.s["stage_since"] + round(h * H) - 60
    t.do("Scheduler", {"kind": "STAGE_RETURN", "reason": "no activity"})
    return t


def door(t, h=6):
    """What the machine itself says to a stop at `h`: the refusal, or None (accepted)."""
    t.ts = t.s["stage_since"] + round(h * H) - 60
    return t.refused("Scheduler", {"kind": "STAGE_RETURN", "reason": "r"})


class TheDecision(unittest.TestCase):
    def test_zero_and_zero_stops_at_6_h_and_not_a_second_before(self):
        t = built()
        self.assertEqual(six(t, 6 - 1 / H), [])
        (k, why), = six(t)
        self.assertEqual(k, "STAGE_RETURN")
        self.assertIn("both build logs, taken at 2 h and 5 h", why)

    def test_one_field_of_one_log_that_is_not_zero_makes_it_stay_once(self):
        for m in MOVES:
            m = dict(m)
            for which in (1, 2):
                extra = {"branch_ts": 1_700_000_000 + 10 ** 6} if m.get("branch_exists") else {}
                t = built(over1=dict(m, **extra) if which == 1 else None, over2=dict(m, **extra) if which == 2 else None)
                self.assertEqual(six(t), [("BUILD_STAYS", "a log shows movement")], (m, which))
                self.assertIn("stays", door(t), (m, which))
                t.do("Scheduler", {"kind": "BUILD_STAYS", "why": "a log shows movement"})
                self.assertEqual(kinds(t, 7), ["BUILD_NOT_CHECKED"], (m, which))            # the pair is spent: two fresh logs are needed

    def test_an_old_branch_is_no_activity_and_one_with_no_push_time_is_not_checked(self):
        self.assertEqual(kinds(built(over1={"branch_exists": True, "branch_ts": 5}, over2={"branch_exists": True, "branch_ts": 5})), ["STAGE_RETURN"])
        for w in ("over1", "over2"):
            self.assertEqual(kinds(built(**{w: {"branch_exists": True}})), ["BUILD_NOT_CHECKED"], w)

    def test_evidence_since_the_first_log_stays_also_in_its_second_and_before_the_first_is_not_asked_here(self):
        for h in (2, 3, 5, 5.5):
            t = log(XT(2), 1, 2)
            if h >= 5:
                log(t, 2, 5)
            t.ts = t.s["stage_since"] + round(h * H) - 60
            t.do("FDE", {"kind": "ACTIVITY", "what": "a push"})
            if h < 5:
                log(t, 2, 5)
            self.assertEqual(six(t), [("BUILD_STAYS", "evidence since the first log")], h)
            self.assertIn("evidence since", door(t), h)

    def test_after_it_stayed_the_next_decision_is_6_h_after_the_last_evidence_on_two_fresh_logs(self):
        t = built()
        t.do("FDE", {"kind": "ACTIVITY", "what": "a push"})                                  # 5 h 1 min
        t.ts = t.s["stage_since"] + 6 * H - 60
        t.do("Scheduler", {"kind": "BUILD_STAYS", "why": "evidence since the first log"})
        ev = t.s["evidence_at"] / H
        log(t, 1, 7.5)
        log(t, 2, 10.5)
        self.assertEqual(kinds(t, ev + 6 - 1 / H), [])
        self.assertIn("early", door(t, ev + 6 - 1 / H))
        self.assertEqual(kinds(t, ev + 6), ["STAGE_RETURN"])

    def test_a_missing_untaken_or_too_close_pair_is_not_checked_and_never_a_stop(self):
        none = {"taken": False, "reason": "no access to the branch list"}
        for t, why in ((built(None, None), "log 1 is missing"), (built(2, None), "log 2 is missing"), (built(None, 5), "log 2 is missing"), (built(over1=none), "log 2 is missing"), (built(over2=none), "log 2 is missing"),
                       (built(2, 5 - 1 / H), "the logs are less than 3 h apart"), (built(2.5, 5), "the logs are less than 3 h apart")):
            self.assertEqual(six(t), [("BUILD_NOT_CHECKED", why)])
            self.assertIn(why, door(t))
        self.assertEqual(kinds(built(2, 5)), ["STAGE_RETURN"])

    def test_not_checked_is_said_once_and_a_pair_that_comes_later_still_decides(self):
        con = db.migrate(db.connect())
        t = XT(2)
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        since = t.s["stage_since"]
        for h in (6, 7, 8):
            scheduler.run_once(con, since + h * H, XE)
        kk = lambda: [json.loads(r[0])["kind"] for r in con.execute("SELECT event FROM events")]
        self.assertEqual((kk().count("BUILD_NOT_CHECKED"), kk().count("STAGE_RETURN")), (1, 0))
        self.assertTrue(any("NOT CHECKED" in x and "Head" in x for _, _, x in scheduler.report_lines(con)))
        for h in (8, 9, 10, 11, 12):
            scheduler.run_once(con, since + h * H, XE)
            scheduler.collect_logs(con, since + h * H, lambda _: dict(ZERO, branch_ts=None), XE)
        self.assertEqual((kk().count("BUILD_LOG"), kk().count("STAGE_RETURN")), (2, 1))

    def test_only_stage_2_has_the_rule_and_only_with_the_ruled_hours(self):
        for step in (0, 1, 3, 4, 5, 6, 7, 8):
            self.assertEqual(six(XT(step), 100), [], step)
        for step in (1, 3, 4, 6):
            self.assertIn("Building", XT(step).refused("CI", dict(ZERO, kind="BUILD_LOG")))
        t = built()
        self.assertEqual([e["event"]["kind"] for e in scheduler.due("T", t.s, t.s["stage_since"] + 30 * H, hours={}) if e["event"]["kind"] in KINDS], [])

    def test_holds_and_waits(self):
        for ev in ({"kind": "SET_HOLD", "why": "w", "release_condition": "c"}, {"kind": "SET_WAITING_ON", "target": "#1", "since": 1, "set_by": "Head"}):
            t = built()
            t.do("Head", ev)
            self.assertEqual(six(t, 40), [], ev["kind"])
            self.assertIn("never stopped", door(t, 40))
        h = log(XT(2), 1, 2)                                                           # 3 h on the wall between the logs, 1 h of building
        h.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})
        h.ts = h.s["stage_since"] + 4 * H
        h.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        log(h, 2, 5)
        self.assertEqual(kinds(h, 20), ["BUILD_NOT_CHECKED"])
        d = log(XT(2), 1, 2)
        d.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})
        log(d, 2, 6)                                                                    # taken during the hold: does not count
        d.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        self.assertEqual(kinds(d, 20), ["BUILD_NOT_CHECKED"])
        v = built()                                                                     # a hold after the logs only moves the decision
        v.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})
        v.ts = v.s["stage_since"] + 20 * H
        v.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        self.assertEqual((kinds(v, 20.5), kinds(v, 30)), ([], ["STAGE_RETURN"]))
        w = built()                                                                     # the clear of a wait gives a fresh pair
        w.do("Head", {"kind": "SET_WAITING_ON", "target": "#1", "since": 1, "set_by": "Head"})
        w.ts = w.s["stage_since"] + 8 * H - 60
        w.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        self.assertEqual((kinds(w, 13.9), kinds(w, 14)), ([], ["BUILD_NOT_CHECKED"]))
        log(w, 1, 10)
        log(w, 2, 13)
        self.assertEqual(kinds(w, 14), ["STAGE_RETURN"])

    def test_pin_live_pr_second_return_and_imported(self):
        t = built()
        t.do("Head", {"kind": "PIN", "reason": "r", "expires": 4_000_000_000})
        self.assertEqual(six(t), [("BUILD_KEPT", "pinned and stuck")])
        t.do("Scheduler", {"kind": "BUILD_KEPT", "line": "pinned and stuck"})
        self.assertEqual(six(t, 7), [])
        self.assertIn("pinned", door(t, 7))
        p = XT(2)
        p.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1, "size": 10})
        log(p, 1, 2)
        log(p, 2, 5)
        self.assertEqual(six(p, 30), [])
        self.assertIn("a live PR", door(p, 30))
        b = stop(built())
        b.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": b.s["body_hash"]})
        back = b.s["stage_return"]["ts"]
        log(b, 1, 2)
        log(b, 2, 5)
        at24 = (back + 24 * H - b.s["stage_since"]) / H
        self.assertEqual(six(b, at24 - 1 / H), [("BUILD_KEPT", "sent back once in 24 h already: for the Head")])
        self.assertIsNotNone(door(b, at24 - 1 / H))
        self.assertEqual(kinds(b, at24), ["STAGE_RETURN"])
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}], "f.json", 1_700_000_000, XE)
        for h in range(1, 9):
            scheduler.run_once(con, 1_700_000_000 + h * H, XE)
            scheduler.collect_logs(con, 1_700_000_000 + h * H, lambda _: dict(ZERO, branch_ts=None), XE)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 2)
        self.assertTrue(any("imported, no builder" in x and "Head" in x for _, _, x in scheduler.report_lines(con)))

    def test_the_two_halves_of_the_rule_never_disagree(self):
        """scheduler.stop_verdict (asked first) and core.mjs stopVerdict (asked again at the write): on random builds no decision of the Scheduler is ever refused by the machine, and a stop is refused whenever the Scheduler says no."""
        stops = checked = 0
        for seed in range(120):
            r = random.Random(seed)
            t = XT(2)
            since, h = t.s["stage_since"], 0.0
            for _ in range(14):
                h += r.choice([0.25, 0.5, 1, 1, 2, 3])
                t.ts = since + round(h * H) - 60
                ev = r.choice([("CI", dict(ZERO, kind="BUILD_LOG", branch_ts=None))] * 5 + [("CI", dict(ZERO, kind="BUILD_LOG", branch_ts=None, commits_since_last=1)), ("CI", {"kind": "BUILD_LOG", "taken": False, "reason": "x"}),
                              ("CI", dict(ZERO, kind="BUILD_LOG", branch_exists=True, branch_ts=since + r.choice([-9, 9 * H]))), ("FDE", {"kind": "ACTIVITY", "what": "p"}), ("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}),
                              ("Head", {"kind": "CLEAR_HOLD", "reason": "r"}), ("Head", {"kind": "SET_WAITING_ON", "target": "#1", "since": 1, "set_by": "Head"}), ("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"}),
                              ("Head", {"kind": "PIN", "reason": "r", "expires": 4_000_000_000}), ("Head", {"kind": "UNPIN", "reason": "r"})])
                t.refused(*ev)
                now = since + round(h * H) + 120
                due = [e for e in scheduler.due("T", t.s, now) if e["event"]["kind"] in KINDS]
                verdict = scheduler.stop_verdict(t.s, now, [2, 5, 6])[0]
                t.ts = now - 60
                if verdict != "stop":
                    before = json.dumps(t._st, sort_keys=True)
                    self.assertIsNotNone(t.refused("Scheduler", {"kind": "STAGE_RETURN", "reason": "r"}), (seed, h, verdict))
                    self.assertEqual(json.dumps(t._st, sort_keys=True), before)
                for e in due:
                    t.ts = now - 60
                    self.assertIsNone(t.refused("Scheduler", e["event"]), (seed, h, e["event"]))
                    checked += 1
                    stops += e["event"]["kind"] == "STAGE_RETURN"
                if t.stage != 2:
                    break
        self.assertGreater(stops, 10)
        self.assertGreater(checked, 80)


class TheLogs(unittest.TestCase):
    def due_at(self, t, h):
        return scheduler.log_due(t.s, t.s["stage_since"] + round(h * H), [2, 5, 6])

    def test_when_a_log_is_owed(self):
        t = XT(2)
        self.assertEqual([self.due_at(t, h) for h in (2 - 1 / H, 2, 9)], [False, True, True])
        log(t, 1, 2)
        self.assertEqual([self.due_at(t, h) for h in (2, 5 - 1 / H, 5)], [False, False, True])
        log(t, 2, 5)
        self.assertEqual([self.due_at(t, h) for h in (5, 8, 30)], [False, False, False])                  # the pair is whole: no third log
        u = log(XT(2), 1, 2, taken=False, reason="x")
        self.assertTrue(self.due_at(u, 3))                                                                   # not read: tried again at the next sweep
        for ev in ({"kind": "SET_HOLD", "why": "w", "release_condition": "c"}, {"kind": "SET_WAITING_ON", "target": "#1", "since": 1, "set_by": "Head"}):
            x = XT(2)
            x.do("Head", ev)
            self.assertFalse(self.due_at(x, 9), ev["kind"])                                                   # a held or waiting build owes no log
        w = built()
        w.do("FDE", {"kind": "ACTIVITY", "what": "p"})
        w.ts = w.s["stage_since"] + 6 * H - 60
        w.do("Scheduler", {"kind": "BUILD_STAYS", "why": "x"})
        e = w.s["evidence_at"] / H
        self.assertEqual([self.due_at(w, h) for h in (e + 2 - 1 / H, e + 2)], [False, True])                  # S2: the window starts at the last evidence

    def test_a_decision_never_rests_on_a_log_of_its_own_sweep_and_a_failed_look_is_not_checked(self):
        con = db.migrate(db.connect())
        t = log(XT(2), 1, 3)
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        since = t.s["stage_since"]

        def sweep(h, look):
            scheduler.run_once(con, since + round(h * H), XE)
            scheduler.collect_logs(con, since + round(h * H), look, XE)
            return con.execute("SELECT stage FROM tickets").fetchone()[0]

        def down(_):
            raise OSError("GitHub is down")
        self.assertEqual(sweep(6, down), 2)
        self.assertEqual(json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]["build_logs"][-1]["text"], "not checked")
        self.assertEqual(sweep(6.5, lambda _: None), 2)
        self.assertEqual(sweep(7, lambda _: dict(ZERO, branch_ts=None)), 2)
        self.assertEqual(sweep(7, lambda _: dict(ZERO, branch_ts=None)), 1)                                   # the next sweep (the same second) decides on it
        signers = {r["signed_by"] for r in con.execute("SELECT event, signed_by FROM events") if json.loads(r["event"])["kind"] == "BUILD_LOG"}
        self.assertEqual(signers, {"CI"})

    def test_the_delta_and_the_text(self):
        t = log(XT(2), 1, 2, lines_added=30)
        log(t, 2, 5, lines_added=20, tests_run=2)
        a, b = t.s["build_logs"]
        self.assertEqual((a["delta"], a["text"], b["text"]), (None, "activity", "activity"))
        self.assertEqual({k: v for k, v in b["delta"].items() if v}, {"lines_added": -10, "tests_run": 2})
        self.assertEqual(built().s["build_logs"][0]["text"], "No activity")


class TheMachineChecksAgain(unittest.TestCase):
    def test_no_stop_without_two_zero_logs_whatever_the_scheduler_says(self):
        none = {"taken": False, "reason": "x"}
        for t in [built(None, None), built(2, None), built(None, 5), built(over1=none), built(over2=none)] + [built(over1=dict(m, branch_ts=2 * 10 ** 9)) for m in MOVES] + [built(over2=dict(m, branch_ts=2 * 10 ** 9)) for m in MOVES]:
            self.assertIn("not stopped", door(t))
            self.assertEqual(t.stage, 2)
        self.assertIn("early", door(built(), 6 - 1 / H))
        self.assertIsNotNone(built().refused("Scheduler", {"kind": "STAGE_RETURN"}))
        self.assertIsNotNone(built().refused("Scheduler", {"kind": "BUILD_STAYS", "why": "no movement at all"}))

    def test_who_signs_what(self):
        for role in ("FDE", "Head", "Human", "Product Manager", "Scheduler", "wanda"):
            self.assertIn("may be signed", XT(2).refused(role, dict(ZERO, kind="BUILD_LOG")))
        for role in ("FDE", "Head", "Human", "Product Manager", "CI", "wanda"):
            for ev in ({"kind": "STAGE_RETURN", "reason": "r"}, {"kind": "BUILD_STAYS", "why": "x"}, {"kind": "BUILD_KEPT", "line": "x"}, {"kind": "BUILD_NOT_CHECKED", "why": "x"}):
                self.assertIn("may be signed", built().refused(role, ev), (role, ev["kind"]))
        self.assertIn("may be signed", XT(2).refused("Scheduler", {"kind": "BUILDER_RELEASED"}))      # the silence rule is gone: the Scheduler releases nobody without logs
        self.assertIsNone(XT(2).refused("Head", {"kind": "BUILDER_RELEASED"}))

    def test_a_bad_log_is_refused_and_a_log_is_never_rewritten(self):
        for over in ({"branch_exists": None}, {"branch_exists": 0}, {"commits_since_last": -1}, {"lines_added": 1.5}, {"lines_removed": None}, {"tests_run": "0"}, {"pr_number": 0}, {"pr_number": "x"},
                     {"taken": False}, {"taken": False, "reason": " "}, {"branch_ts": "soon"}, {"branch_ts": 1.5}):
            self.assertIsNotNone(XT(2).refused("CI", dict(dict(ZERO, kind="BUILD_LOG"), **over)), over)
        for f in ZERO:
            ev = dict(ZERO, kind="BUILD_LOG")
            ev.pop(f)
            self.assertIsNotNone(XT(2).refused("CI", ev), f)                          # all six fields: a field not looked at is not zero
        t = built()
        t.ts = t.s["build_logs"][-1]["ts"] - 60
        self.assertIn("already a log", t.refused("CI", dict(ZERO, kind="BUILD_LOG", tests_run=4)))


class TheStop(unittest.TestCase):
    def test_it_releases_builder_and_owner_keeps_the_record_and_deletes_nothing(self):
        t = XT(2)
        t.do("Head", {"kind": "OWNER_SET", "owner": "cap"})
        log(t, 1, 2)
        log(t, 2, 5)
        who = dict(t.s["builder"])
        stop(t)
        r = t.s["stage_return"]
        self.assertEqual((t.stage, t.s["builder"], t.s["owner"], t.s["closed"], t.s["build_logs"]), (1, None, None, None, []))
        self.assertEqual((r["reason"], r["owner"], r["builder"], r["clean_up"], len(r["logs"])), ("no activity", "cap", who, "park the branch (keep it, delete nothing)", 2))
        self.assertEqual(t.s["lint"]["hash"], t.s["body_hash"])
        self.assertEqual(t.s["blocked_by"], "builder released")

    def test_a_new_visit_starts_with_no_logs(self):
        t = stop(built())
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": t.s["body_hash"]})
        self.assertEqual((t.stage, t.s["build_logs"], len(t.s["build_logs_past"])), (2, [], 2))      # kept, not counted
        self.assertEqual(six(t), [("BUILD_NOT_CHECKED", "log 1 is missing")])

    def test_a_replay_gives_the_same_state(self):
        t = stop(built())
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"], "accepted")
        before = [tuple(r) for r in con.execute("SELECT stage, flags, snapshot FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT stage, flags, snapshot FROM tickets")], before)

    def test_an_imported_row_is_not_handed_over_by_a_log(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}], "f.json", 1_700_000_000, XE)
        r = ledger.submit(con, {"ticket": "9", "event": dict(ZERO, kind="BUILD_LOG", n=1), "signed_by": "CI", "order_ref": "o", "ts": 1_700_000_100}, XE)
        self.assertEqual((r["status"], con.execute("SELECT stage FROM tickets").fetchone()[0]), ("accepted", 2))


class TheStage2Count(unittest.TestCase):
    def chased(self, n):
        t = XT(2)
        for _ in range(n):
            t.ts += 2 * H                                                                # RR:133, Q13: at 2 h, and the next 2 h later
            t.do("Scheduler", {"kind": "CHASE"})
        log(t, 1, 2)
        log(t, 2, 5)
        return stop(t)

    def back(self, t):
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": t.s["body_hash"]})
        return t

    def test_one_chase_is_kept_for_the_same_builder_and_starts_again_for_a_new_one(self):      # S4 (25-11, provisional) after C
        n = self.back(self.chased(1))
        self.assertNotIn("2", n.s["loops"])
        t = self.chased(1)
        self.assertEqual(t.s["loops"]["2"]["attempts"], {"_": 1})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        self.assertEqual((t.stage, t.s["loops"]["2"]["attempts"], t.s["loops"]["2"]["escalated"]), (2, {"_": 1}, None))
        t.ts += 2 * H
        t.do("Scheduler", {"kind": "CHASE"})
        self.assertEqual(t.s["loops"]["2"]["escalated"]["to"], "Head")

    def test_after_two_chases_it_stays_escalated_at_1_and_at_2_until_the_head_resolves_it(self):
        t = self.chased(2)
        self.assertEqual(t.stage, 1)
        self.assertIn("escalated to Head", t.s["blocked_by"])
        self.back(t)
        self.assertEqual(t.s["loops"]["2"]["escalated"]["to"], "Head")
        self.assertIn("escalated to Head", t.s["blocked_by"])
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 2, "reason": "r"})
        self.assertIsNone(t.s["loops"]["2"]["escalated"])
        u = self.chased(2)
        self.assertIsNone(u.refused("Head", {"kind": "LOOP_RESOLVED", "stage": 2, "reason": "r"}))      # also while it is at 1
        self.assertNotIn("escalated", u.s["blocked_by"])

    def test_it_is_kept_for_this_one_return_only(self):
        t = self.back(self.chased(1))
        t.do("Head", {"kind": "BUILDER_RELEASED"})                                      # another way down, not the stop
        self.assertNotIn("2", t.s["loops"])
        u = self.chased(1)
        u.do("FDE", {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]})              # below stage 1
        self.assertEqual(u.stage, 0)
        self.assertNotIn("2", u.s["loops"])


class TheStage4Count(unittest.TestCase):
    def changes(self, t, n, head):
        t.do("FDE", {"kind": "READ_CHANGES", "head": head, "actor": f"reader-{n}", "points": ["AP1"]})

    def again(self, t, head):
        t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        t.green(head)

    def test_changes_fix_changes_reaches_the_cap_and_the_escalation_outlives_the_next_fix(self):
        t = XT(4)
        self.changes(t, 1, H1)
        self.again(t, H2)
        self.assertEqual((t.stage, t.s["loops"]["4"]["attempts"]), (4, {"_": 1}))
        self.changes(t, 2, H2)
        self.assertEqual(t.s["loops"]["4"]["escalated"]["to"], "wanda")
        self.again(t, "c" * 40)
        t.do("FDE", {"kind": "READ_APPROVE", "head": "c" * 40, "actor": "reader-3", "points": list(POINTS)})
        self.assertEqual(t.stage, 4)                                                     # held until wanda resolves it
        t.do("wanda", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
        self.assertEqual(t.stage, 5)

    def test_the_count_outlives_a_drop_to_0_too(self):
        t = XT(4)
        self.changes(t, 1, H1)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]})
        self.assertEqual((t.stage, t.s["loops"]["4"]["attempts"]), (0, {"_": 1}))

    def test_reaching_5_ends_the_count(self):
        t = XT(4)
        self.changes(t, 1, H1)
        self.again(t, H2)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-2", "points": list(POINTS)})
        self.assertEqual(t.stage, 5)
        self.assertNotIn("4", t.s["loops"])

    def test_the_numbers_are_in_the_gate_files_and_no_other_loop_has_one(self):
        self.assertEqual({g: rs["loop"].get("keep_until") for g, rs in rulesets.load_all().items() if rs["loop"].get("keep_until") is not None}, {"PT_MAP_CI": 4, "READ": 5})                                      # Q10 (25-11, provisional with 00:58): stage 3 until 4
        for bad in (4, 3, 8, "5", True, 5.0):
            rs = json.loads(json.dumps(rulesets.load_all()["READ"]))
            rs["loop"]["keep_until"] = bad
            self.assertTrue(any("keep_until" in p for p in rulesets.validate(rs)), bad)


if __name__ == "__main__":
    unittest.main()
