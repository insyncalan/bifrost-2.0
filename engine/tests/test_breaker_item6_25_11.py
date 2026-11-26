"""Updated build plan item 6: 'Circuit breaker across rows (N refusals or escalations in a window pause the sweep and tell Jarvis) and a no-progress counter per row'. The numbers are NOT ruled: BUILDER.json
`circuit_breaker` is null (OFF) in the shipped files; these tests put N=3 and 1 h in a COPY of the files. The pause is a signed event on the row that tripped it (flags.sweep_pause in that row's state).
LIMIT: nothing is sent to anybody: 'tell' is the report line of the event, the sweep's result and GET /api/sweep_paused. No number and no action are ruled for the no-progress counter: it is counted and shown only."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, rulesets, scheduler  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

H = 3600
ON = {"n": 3, "window_h": 1, "resumed_by": ["Head", "Human"]}
ALL = rulesets.load_all()


def folder(breaker):
    d = Path(tempfile.mkdtemp())
    for g, body in ALL.items():
        b = copy.deepcopy(body)
        if g == "BUILDER":
            b["circuit_breaker"] = breaker
        (d / f"{g}.json").write_text(json.dumps(b))
    return d


class Base(unittest.TestCase):
    breaker = ON

    @classmethod
    def setUpClass(cls):
        cls.dir = folder(cls.breaker)
        cls.eng = XEngine(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.eng.close()
        shutil.rmtree(cls.dir, True)

    def setUp(self):
        p = mock.patch.object(rulesets, "RULESETS", self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.con, self.n = db.migrate(db.connect()), 0
        for i in range(1, 7):                                    # six rows at stage 4, all of one time
            self.load(f"T{i}", XT(4))
        self.t0 = XT(4).s["stage_since"]
        self.now = self.t0 + 10 * 60

    def load(self, ticket, t):
        for i, (by, ev, ts) in enumerate(t.log):
            r = ledger.submit(self.con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{i}", "ts": ts}, self.eng)
            self.assertEqual(r["status"], "accepted", r)

    def send(self, ticket, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"x{self.n}", "ts": ts}, self.eng)

    def refuse(self, ticket, ts):
        self.assertEqual(self.send(ticket, "Head", {"kind": "REOPEN"}, ts)["status"], "rejected")

    def escalate(self, ticket, ts):
        for i in (1, 2):
            r = self.send(ticket, "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{i}", "points": ["AP1"]}, ts)
            self.assertEqual(r["status"], "accepted", r)
        self.assertIn(ticket, {e["ticket"] for e in readapi.escalations(self.con)})

    def sweep(self, now=None):
        return scheduler.run_once(self.con, now or self.now, self.eng)

    def kinds(self, ticket=None):
        return [json.loads(r["event"])["kind"] for r in self.con.execute("SELECT ticket, event FROM events ORDER BY seq") if ticket in (None, r["ticket"])]

    def log(self):
        return [tuple(r) for r in self.con.execute("SELECT * FROM events ORDER BY seq")]

    def rows(self):
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets ORDER BY ticket")]

    def flags(self, ticket):
        return view(ledger.load_state(self.con, ticket))["flags"]

    def trip(self, ts=None):
        ts = ts or self.now - 5
        for i, t in enumerate(("T1", "T2", "T3")):
            self.refuse(t, ts + i)
        res = self.sweep()
        self.assertEqual(res["paused"], ["T3"])
        return res

    def resume(self, ts=None, by="Head", ticket="T3", reason="looked at it"):
        return self.send(ticket, by, {"kind": "SWEEP_RESUMED", "reason": reason}, ts or self.now + 60)


class ThePause(Base):
    def test_three_rows_refused_in_the_window_pause_the_sweep_by_a_signed_event(self):
        res = self.trip()
        self.assertEqual(res, {"emitted": 1, "accepted": 1, "duplicate": 0, "rejected": 0, "paused": ["T3"]})
        r = self.con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        self.assertEqual((r["ticket"], r["signed_by"], r["ts"], r["from_state"], r["to_state"]), ("T3", "Scheduler", self.now, "S4", "S4"))
        ev = json.loads(r["event"])
        self.assertEqual(ev, {"kind": "SWEEP_PAUSED", "scheduler": 1, "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["T1", "T2", "T3"]})
        self.assertEqual(self.flags("T3")["sweep_pause"], {"ts": self.now, "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["T1", "T2", "T3"]})

    def test_two_rows_do_not_and_four_do(self):
        self.refuse("T1", self.now - 2)
        self.refuse("T2", self.now - 2)
        self.assertNotIn("paused", self.sweep())
        self.refuse("T5", self.now - 1)
        self.refuse("T4", self.now - 1)
        self.assertEqual(self.sweep()["paused"], ["T5"])         # the latest one; of one second the last name
        self.assertEqual(self.flags("T5")["sweep_pause"]["rows"], ["T1", "T2", "T4", "T5"])

    def test_a_tripped_sweep_sends_nothing_else(self):
        n = self.t0 + 9 * H
        for t in ("T1", "T2", "T3"):
            self.refuse(t, n - 1)
        self.assertEqual(self.sweep(n)["emitted"], 1)
        self.assertEqual([k for k in self.kinds() if k.startswith("STUCK")], [])

    def test_the_row_that_came_last_carries_it_and_the_rows_are_in_order(self):
        self.escalate("T1", self.now - 60)
        self.refuse("T3", self.now - 50)
        self.refuse("T2", self.now - 40)
        self.refuse("T2", self.now - 55)
        self.assertEqual(self.sweep()["paused"], ["T2"])
        self.assertEqual(self.flags("T2")["sweep_pause"]["rows"], ["T1", "T2", "T3"])

    def test_a_rows_last_one_counts_whichever_kind_it_is(self):
        self.escalate("T1", self.now - 60)
        self.refuse("T3", self.now - 50)
        self.refuse("T2", self.now - 45)
        self.refuse("T1", self.now - 40)
        self.assertEqual(self.sweep()["paused"], ["T1"])

    def test_many_refusals_of_one_row_are_one_row(self):
        for i in range(9):
            self.refuse("T1", self.now - 1 - i)
        self.refuse("T2", self.now - 1)
        self.assertNotIn("paused", self.sweep())

    def test_three_rows_escalated_pause_it(self):
        for t in ("T2", "T4", "T6"):
            self.escalate(t, self.now - 60)
        self.assertEqual(self.sweep()["paused"], ["T6"])

    def test_refusals_and_escalations_count_together_and_a_row_with_both_is_one(self):
        self.escalate("T1", self.now - 60)
        self.refuse("T1", self.now - 50)
        self.refuse("T2", self.now - 50)
        self.assertNotIn("paused", self.sweep())
        self.escalate("T3", self.now - 40)
        self.assertEqual(self.sweep()["paused"], ["T3"])

    def test_the_window(self):
        n = self.t0 + 100 * H
        self.sweep(n)
        self.refuse("T1", n - H)                                 # exactly one hour old: out
        self.refuse("T2", n)
        self.refuse("T3", n)
        self.refuse("T4", n + 1)                                 # after now: not yet
        self.assertNotIn("paused", self.sweep(n))
        self.refuse("T1", n - H + 1)
        self.assertEqual(self.sweep(n)["paused"], ["T3"])

    def test_the_window_for_an_escalation(self):
        for t in ("T1", "T2", "T3"):
            self.escalate(t, self.now)
        self.assertNotIn("paused", self.sweep(self.now - 1))      # not yet
        self.assertNotIn("paused", self.sweep(self.now + H))
        self.assertEqual(self.sweep(self.now + H - 1)["paused"], ["T3"])

    def test_a_refusal_that_names_no_row_of_the_ledger_is_no_row(self):
        for i in range(5):
            self.send(f"NO{i}", "Head", {"kind": "REOPEN"}, self.now - 1)
            self.send(None, "Head", {"kind": "REOPEN"}, self.now - 1)
        self.refuse("T1", self.now - 1)
        self.refuse("T2", self.now - 1)
        self.assertNotIn("paused", self.sweep())

    def test_a_closed_row_can_carry_it_and_can_resume_it(self):
        self.assertEqual(self.send("T3", "Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "x"}, self.now - 9)["status"], "accepted")
        self.refuse("T1", self.now - 5)
        self.refuse("T2", self.now - 4)
        self.assertEqual(self.send("T3", "Head", {"kind": "PIN", "reason": "x", "expires": self.now + 9}, self.now - 3)["status"], "rejected")
        self.assertEqual(self.sweep()["paused"], ["T3"])
        self.assertEqual(self.resume()["status"], "accepted")
        st = view(ledger.load_state(self.con, "T3"))
        self.assertEqual((st["closed"]["kind"], st["late_alarm"]), ("withdrawn", None))

    def test_the_event_changes_nothing_else_of_the_row(self):
        was = view(ledger.load_state(self.con, "T3"))
        self.trip()
        st = view(ledger.load_state(self.con, "T3"))
        st["flags"].pop("sweep_pause")
        self.assertEqual({k for k in st if st[k] != was.get(k)}, {"version_events"})

    def test_an_imported_row_stays_imported(self):
        for t in (101, 102, 103):
            self.send(str(t), "Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None}, self.now - 30)
            self.send(str(t), "Head", {"kind": "MIGRATED", "row": t, "legacy": {"stage": 3}, "source": {"file": "f", "row_sha": "s"}}, self.now - 30)
            self.refuse(str(t), self.now - 10)
        self.assertEqual(self.sweep()["paused"], ["103"])
        self.assertEqual(self.resume(ticket="103")["status"], "accepted")
        st = view(ledger.load_state(self.con, "103"))
        self.assertEqual((st["stage"], st["legacy"]["stage"]), (3, 3))

    def test_the_sweeps_own_refusals_count_at_its_end(self):
        # a fact that lands between the read and the write refuses the sweep's word on each row
        n = self.t0 + 9 * H
        seen = []

        def between():
            seen.append(1)
            if len(seen) <= 3:
                self.send(f"T{len(seen)}", "Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "x"}, n)
        res = scheduler.run_once(self.con, n, self.eng, between)
        self.assertEqual((res["paused"], self.kinds().count("SWEEP_PAUSED")), (["T3"], 1))
        self.assertIn("STUCK_ALERT", self.kinds("T6"))          # a sweep that is under way is finished
        before = self.log()
        self.assertEqual(scheduler.run_once(self.con, n, self.eng), {"emitted": 0, "accepted": 0, "duplicate": 0, "rejected": 0, "paused": ["T3"]})
        self.assertEqual(self.log(), before)

    def test_the_report_line_is_for_the_head(self):
        self.trip()
        (_, t, text), = scheduler.report_lines(self.con)
        self.assertEqual((t, text), ("T3", "ticket T3: Head: the SWEEP IS PAUSED: 3 rows refused or escalated within 1 h (T1, T2, T3); nothing is sent until Head or Human signs SWEEP_RESUMED on this row"))


class WhilePaused(Base):
    def test_a_paused_sweep_emits_nothing_however_late(self):
        self.trip()
        before, rej = self.log(), self.con.execute("SELECT count(*) FROM rejected").fetchone()[0]
        for h in (0, 1, 9, 100):
            self.assertEqual(self.sweep(self.now + h * H), {"emitted": 0, "accepted": 0, "duplicate": 0, "rejected": 0, "paused": ["T3"]})
        self.assertEqual((self.log(), self.con.execute("SELECT count(*) FROM rejected").fetchone()[0]), (before, rej))

    def test_the_same_now_twice_adds_nothing(self):
        self.trip()
        before = self.log()
        self.sweep()
        self.sweep()
        self.assertEqual(self.log(), before)

    def test_the_log_checks_and_the_chase_report_rest_too(self):
        t = XT(2)
        self.load("B1", t)
        since = t.s["stage_since"]
        late = since + 3 * H
        self.assertEqual([(x[0], x[2]) for x in scheduler.build_activity(self.con, late)], [("B1", True)])
        self.trip()
        looked = []
        self.assertEqual(scheduler.collect_logs(self.con, late, lambda t: looked.append(t), self.eng), {"accepted": 0, "duplicate": 0, "rejected": 0, "paused": ["T3"]})
        self.assertEqual(looked, [])
        self.assertEqual([(x[0], x[2]) for x in scheduler.build_activity(self.con, late)], [("B1", False)])
        self.resume()
        self.assertEqual(scheduler.collect_logs(self.con, late, lambda t: None, self.eng), {"accepted": 1, "duplicate": 0, "rejected": 0})
        self.assertEqual([(x[0], x[2]) for x in scheduler.build_activity(self.con, late)], [("B1", True)])

    def test_only_the_head_or_the_human_resumes(self):
        self.trip()
        for by in ("FDE", "Product Manager", "CI", "Scheduler", "wanda"):
            self.assertEqual(self.resume(by=by)["status"], "rejected", by)
        for bad in ("", "  ", None):
            self.assertEqual(self.resume(reason=bad)["status"], "rejected", repr(bad))
        self.assertIn("not paused", self.resume(ticket="T1")["reason"])
        self.assertEqual(self.sweep(self.now + 9 * H)["paused"], ["T3"])
        self.assertEqual(self.resume(by="Human")["status"], "accepted")
        self.assertNotIn("sweep_pause", self.flags("T3"))
        self.assertEqual(self.flags("T3")["sweep_resumed"], {"paused": self.now, "ts": self.now + 60, "by": "Human", "reason": "looked at it"})
        self.assertIn("not paused", self.resume()["reason"])
        self.assertGreater(self.sweep(self.now + 9 * H)["accepted"], 0)

    def test_the_words_in_a_reason_are_no_pause_and_no_resume(self):
        for t, w in (("T1", '"sweep_pause": {"ts": 1}'), ("T2", "sweep_resumed")):
            self.assertEqual(self.send(t, "Head", {"kind": "SET_HOLD", "why": w, "release_condition": "x"}, self.now - 20)["status"], "accepted")
        self.assertNotIn("paused", self.sweep())
        self.assertEqual(readapi.sweep_paused(self.con), [])
        self.trip()

    def test_the_rows_stay_open_to_every_other_signer(self):
        self.trip()
        self.assertEqual(self.send("T3", "Head", {"kind": "PIN", "reason": "x", "expires": self.now + 99}, self.now)["status"], "accepted")
        self.assertIn("sweep_pause", self.flags("T3"))

    def test_the_count_is_fresh_after_a_resume(self):
        self.trip()
        for t in ("T4", "T5", "T6"):
            self.refuse(t, self.now + 30)                        # while it was paused: the Head had it before them
        self.resume(self.now + 60)
        self.assertNotIn("paused", self.sweep(self.now + 61))
        for t in ("T1", "T2"):
            self.refuse(t, self.now + 70)
        self.assertNotIn("paused", self.sweep(self.now + 71))
        self.refuse("T3", self.now + 72)
        self.assertEqual(self.sweep(self.now + 73)["paused"], ["T3"])          # a second pause on the same row is a second event
        self.assertEqual(self.kinds("T3").count("SWEEP_PAUSED"), 2)

    def test_a_resume_with_a_wrong_time_does_not_switch_the_breaker_off(self):
        for wrong in (self.now - 9 * H, self.now + 900 * H):
            self.setUp()
            self.trip()
            self.assertEqual(self.resume(wrong)["status"], "accepted")
            self.assertNotIn("paused", self.sweep(self.now + 20), wrong)        # and does not bring the old ones back
            for t in ("T4", "T5", "T6"):
                self.refuse(t, self.now + 30)
            self.assertEqual(self.sweep(self.now + 40)["paused"], ["T6"], wrong)

    def test_two_open_pauses_need_two_resumes(self):
        self.trip()
        ev = {"kind": "SWEEP_PAUSED", "scheduler": 1, "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["T1", "T2", "T4"]}
        self.assertEqual(self.send("T4", "Scheduler", ev, self.now)["status"], "accepted")      # two sweeps at one time
        self.assertEqual(self.sweep()["paused"], ["T3", "T4"])
        self.resume()
        self.assertEqual(self.sweep(self.now + 90)["paused"], ["T4"])
        self.resume(ticket="T4")
        self.assertNotIn("paused", self.sweep(self.now + 90))

    def test_the_read_api_shows_it(self):
        self.assertEqual(readapi.route(self.con, "/api/sweep_paused"), (200, {"sweep_paused": []}))
        self.trip()
        code, got = readapi.route(self.con, "/api/sweep_paused")
        self.assertEqual((code, [(r["ticket"], r["pause"]["rows"]) for r in got["sweep_paused"]]), (200, [("T3", ["T1", "T2", "T3"])]))


class RebuildAndRestart(Base):
    def test_the_pause_and_the_resume_survive_a_rebuild(self):
        self.trip()
        was = self.rows()
        ledger.rebuild(self.con, self.eng)
        self.assertEqual(self.rows(), was)
        self.assertEqual(self.sweep(self.now + 5 * H)["paused"], ["T3"])
        self.resume()
        was = self.rows()
        ledger.rebuild(self.con, self.eng)
        self.assertEqual(self.rows(), was)
        self.assertNotIn("paused", self.sweep(self.now + 61))     # the fresh count is in the log as well

    def test_it_survives_a_restart(self):
        f = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, f, True)
        self.trip()
        disk = db.connect(str(f / "x.db"))
        self.con.backup(disk)
        disk.close()
        con = db.migrate(db.connect(str(f / "x.db")))
        eng = XEngine(self.dir)
        self.addCleanup(eng.close)
        self.addCleanup(con.close)
        self.assertEqual(scheduler.run_once(con, self.now + 9 * H, eng)["paused"], ["T3"])

    def test_a_log_with_a_pause_folds_on_files_that_have_none_and_it_is_still_the_heads_to_resume(self):
        self.trip()
        was = [(r["ticket"], r["snapshot"]) for r in self.con.execute("SELECT ticket, snapshot FROM tickets ORDER BY ticket")]
        ledger.rebuild(self.con, XE)                              # the shipped files: circuit_breaker null
        self.assertEqual([(r["ticket"], r["snapshot"]) for r in self.con.execute("SELECT ticket, snapshot FROM tickets ORDER BY ticket")], was)
        with mock.patch.object(rulesets, "RULESETS", rulesets.ROOT / "rulesets"):
            self.assertEqual(scheduler.run_once(self.con, self.now + 9 * H, XE)["paused"], ["T3"])
            self.assertEqual(ledger.submit(self.con, {"ticket": "T3", "event": {"kind": "SWEEP_RESUMED", "reason": "r"}, "signed_by": "FDE", "order_ref": "q1", "ts": self.now + 1}, XE)["status"], "rejected")
            self.assertEqual(ledger.submit(self.con, {"ticket": "T3", "event": {"kind": "SWEEP_RESUMED", "reason": "r"}, "signed_by": "Head", "order_ref": "q2", "ts": self.now + 1}, XE)["status"], "accepted")
            self.assertNotIn("paused", scheduler.run_once(self.con, self.now + 9 * H, XE))

    def test_a_resume_in_a_replay_is_never_a_stop(self):
        s = XT(4)
        st = view(XE.decide(s._st, "Head", {"kind": "SWEEP_RESUMED", "reason": "x"}, s.ts + 1, fold=True))
        self.assertNotIn("sweep_resumed", st["flags"])
        self.assertEqual(st["last_ts"], s.ts + 1)                 # folded as an event, not as one that cannot be read


class Skeptic(Base):
    """25-11 05:2x, the reader of item 6: each of these was tried against the first version; the ones that failed on it say so."""
    PAUSE = {"kind": "SWEEP_PAUSED", "scheduler": 1, "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["T1", "T2", "T3"]}

    def sent(self):
        return [(r["ticket"], json.loads(r["event"])["kind"]) for r in self.con.execute("SELECT ticket, event FROM events WHERE signed_by IN ('Scheduler', 'CI') AND seq > ? ORDER BY seq", (self.seq0,))]

    def mark(self):
        self.seq0 = self.con.execute("SELECT max(seq) FROM events").fetchone()[0]

    def at(self, k, do):
        seen = []

        def between():
            seen.append(1)
            if len(seen) == k:
                do()
        return between

    def test_a_pause_that_lands_in_the_middle_of_a_sweep_stops_it(self):      # red: T2 to T6 were still sent
        n = self.t0 + 9 * H
        self.mark()
        res = scheduler.run_once(self.con, n, self.eng, self.at(2, lambda: self.send("T5", "Scheduler", self.PAUSE, n)))
        self.assertEqual(res, {"emitted": 2, "accepted": 2, "duplicate": 0, "rejected": 0, "paused": ["T5"]})
        self.assertEqual(self.sent(), [("T1", "STUCK_ALERT"), ("T1", "STUCK_CHECK"), ("T5", "SWEEP_PAUSED")])

    def test_a_pause_that_lands_while_a_log_is_looked_at_stops_the_log_checks(self):      # red: both logs were recorded
        self.load("B1", XT(2))
        self.load("B2", XT(2))
        late = XT(2).s["stage_since"] + 3 * H
        self.mark()

        def look(t):
            if t == "B2":
                self.send("T5", "Scheduler", self.PAUSE, late)
        self.assertEqual(scheduler.collect_logs(self.con, late, look, self.eng), {"accepted": 1, "duplicate": 0, "rejected": 0, "paused": ["T5"]})
        self.assertEqual(self.sent(), [("B1", "BUILD_LOG"), ("T5", "SWEEP_PAUSED")])

    def test_a_sweep_that_ends_after_another_one_paused_makes_no_second_pause(self):      # red: paused on T3 and on T4
        n = self.t0 + 10 * 60                                                             # nothing is due: the sweep is at its end when it sees the other one's pause

        def other():
            for i, t in enumerate(("T1", "T2", "T3")):
                self.refuse(t, n - 3 + i)
            self.assertEqual(scheduler.run_once(self.con, n, self.eng)["paused"], ["T3"])
            self.refuse("T4", n)
        res = scheduler.run_once(self.con, n, self.eng, self.at(2, other))
        self.assertEqual((res["paused"], self.kinds().count("SWEEP_PAUSED")), (["T3"], 1))

    def test_a_pause_with_a_time_to_come_does_not_switch_the_breaker_off_after_its_resume(self):      # red: nothing counted until that time
        self.assertEqual(self.send("T1", "Scheduler", self.PAUSE, self.now + 900 * H)["status"], "accepted")
        self.refuse("T2", self.now + 1)
        self.assertEqual(self.resume(self.now + 5, ticket="T1")["status"], "accepted")
        for t in ("T4", "T5"):
            self.refuse(t, self.now + 30)
        self.assertNotIn("paused", self.sweep(self.now + 40))                              # T2 was before the resume
        self.refuse("T6", self.now + 41)
        self.assertEqual(self.sweep(self.now + 42)["paused"], ["T6"])

    def test_no_pause_of_a_log_is_without_a_role_that_can_end_it(self):                    # red: refused to everybody, for good
        for bad in (None, [], ["FDE"], ["Jarvis", 3], 7, {"Head": 1}):
            self.setUp()
            self.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,'Scheduler','raw',ts+60,rulesets,to_state,to_state FROM events WHERE ticket='T1' ORDER BY seq DESC LIMIT 1",
                             (db.canon(dict(self.PAUSE, resumed_by=bad)),))
            ledger.rebuild(self.con, self.eng)
            self.assertEqual(self.sweep()["paused"], ["T1"], bad)
            for by in ("FDE", "Product Manager", "CI", "Scheduler", "wanda"):
                self.assertEqual(self.resume(by=by, ticket="T1")["status"], "rejected", (bad, by))
            self.assertEqual(self.resume(ticket="T1")["status"], "accepted", bad)
            was = self.rows()
            ledger.rebuild(self.con, self.eng)
            self.assertEqual((self.rows(), readapi.sweep_paused(self.con)), (was, []))

    def test_every_kind_of_row_takes_a_pause_gives_it_back_and_keeps_all_the_rest(self):
        from bifrost import importer
        end = XT(8).ts + 100
        for st in range(9):
            for base, hold in ((200, None), (300, "held in the old ledger")):
                row = {"row": base + st, "stage": st, "release": "1.4.0", "owner": "cap", "pr": 70 + st, "tagged": st == 8, "src": "x", "hold": hold}
                self.assertEqual(importer.import_rows(self.con, [row], "f", end - 50, self.eng, append=True)["imported"], 1)
            for k in "NHWCZ":
                self.load(f"{k}{st}", XT(st))
            for k, ev in (("H", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}), ("W", {"kind": "SET_WAITING_ON", "target": "#1", "since": 1, "set_by": "x"}),
                          ("C", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "x"})):
                self.send(f"{k}{st}", "Head", ev, end - 20)
            s = ledger.load_state(self.con, f"Z{st}")                                       # frozen by an older version
            self.con.execute("UPDATE tickets SET snapshot=? WHERE ticket=?", (json.dumps(dict(s, status="error", error={"message": "x"})), f"Z{st}"))
        for t in [r["ticket"] for r in self.con.execute("SELECT ticket FROM tickets").fetchall()]:
            was = view(ledger.load_state(self.con, t))
            self.assertEqual(self.send(t, "Scheduler", self.PAUSE, end)["status"], "accepted", t)
            self.assertEqual([r["ticket"] for r in readapi.sweep_paused(self.con)], [t])
            for by in ("FDE", "Product Manager", "CI", "Scheduler", "wanda"):
                self.assertEqual(self.resume(end + 5, by, t)["status"], "rejected", (t, by))
            self.assertEqual(self.resume(end + 9, "Human", t)["status"], "accepted", t)
            st = view(ledger.load_state(self.con, t))
            st["flags"].pop("sweep_resumed")
            self.assertEqual({k for k in {*st, *was} if st.get(k) != was.get(k)} - {"version_events", "last_ts"}, set(), t)
        was = self.rows()
        ledger.rebuild(self.con, self.eng)
        self.assertEqual(self.rows(), was)

    def test_no_other_event_ends_a_pause(self):
        kinds = self.eng.kinds
        full = {"reason": "r", "why": "w", "release_condition": "c", "close_kind": "withdrawn", "ref": "r", "head": H1, "actor": "zz", "hash": "v9", "points": ["AP1"], "name": "Scan", "cause": "c", "state": "open", "seen_ts": 1,
                "pr": 5, "size": 4, "owner": "cap", "release": "1.4", "stage": 3, "expires": 2_000_000_000, "merge_sha": "m" * 40, "head8": H1[:8], "passed": True, "acceptance_verified_sha": "m" * 40, "builder": "b", "target": "#1",
                "since": 1, "set_by": "x", "x": 1, "y": 2, "follow_up_id": "9", "row": 5, "legacy": {"stage": 3}, "source": {"a": 1}, "cut": "c", "what": "x"}
        took = set()
        for st in range(9):
            t = XT(st, engine=self.eng)
            t.do("Scheduler", self.PAUSE)
            for k in kinds:
                for by in self.eng.signers.get(k, ["CI", "Head"]):
                    for body in ({}, full):
                        if k == "SWEEP_RESUMED":
                            continue
                        try:
                            s = view(self.eng.decide(t._st, by, dict(body, kind=k), t.ts + 60))
                        except Rejected:
                            continue
                        took.add(k)
                        self.assertIn("sweep_pause", s["flags"], (st, k, by))
        self.assertGreater(len(took), 40)

    def test_a_second_import_and_a_verify_keep_the_pause(self):
        from bifrost import importer
        row = {"row": 401, "stage": 8, "release": "1.4.0", "owner": "cap", "pr": 70, "tagged": True, "src": "x"}
        importer.import_rows(self.con, [row], "f", self.now - 50, self.eng, append=True)
        self.assertEqual(self.send("401", "Scheduler", self.PAUSE, self.now)["status"], "accepted")
        for i, st in enumerate((7, 3, 8, 0)):
            again = dict(row, stage=st, tagged=st == 8)
            self.assertEqual(importer.import_rows(self.con, [again], "g", self.now + 5 + i, self.eng, append=True)["imported"], 1)
            v = importer.verify(self.con, [again], self.eng)
            self.assertEqual((v["rebuilt_equal"], v["mismatches"]), (True, []))
            self.assertEqual(self.sweep(self.now + 10 + i)["paused"], ["401"])
        self.assertEqual(self.resume(ticket="401")["status"], "accepted")


class HumanOnly(Base):
    breaker = dict(ON, resumed_by=["Human"])

    def test_who_resumes_is_the_files_and_is_kept_with_the_pause(self):
        self.trip()
        self.assertIn('only ["Human"] may resume', self.resume(by="Head")["reason"])
        self.assertEqual(self.resume(by="Human")["status"], "accepted")


class TheDoor(Base):
    """The machine asks the rule again at the write: a pause is never typed."""

    def test_a_pause_that_is_not_the_files_is_refused(self):
        good = {"kind": "SWEEP_PAUSED", "scheduler": 1, "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["T1", "T2", "T3"]}
        for word, bad in (("rows", {"rows": ["T1", "T2"]}), ("rows", {"rows": ["T1", "T2", "T2"]}), ("rows", {"rows": ["T1", "T2", 3]}), ("rows", {"rows": ["T1", "T2", " "]}), ("names its rows", {"rows": "T1, T2, T3"}),
                          ("numbers", {"n": 2}), ("numbers", {"window_h": 2}), ("numbers", {"resumed_by": ["Head"]}), ("missing", {"rows": None})):
            got = self.send("T1", "Scheduler", {**good, **bad}, self.now)
            self.assertEqual(got["status"], "rejected", bad)
            self.assertIn(word, got["reason"])
        for by in ("Head", "Human", "CI", "FDE"):
            self.assertEqual(self.send("T1", by, good, self.now)["status"], "rejected", by)
        self.assertEqual(self.send("T1", "Scheduler", good, self.now)["status"], "accepted")
        self.assertIn("already", self.send("T1", "Scheduler", good, self.now)["reason"])


class Off(Base):
    """null = OFF: what the shipped files say."""
    breaker = None

    def test_the_shipped_files_are_off(self):
        b = json.loads((rulesets.ROOT / "rulesets" / "BUILDER.json").read_text())
        self.assertIn("circuit_breaker", b)
        self.assertIsNone(b["circuit_breaker"])
        self.assertIsNone(XE.config["circuit_breaker"])

    def run_both(self, noisy):
        self.setUp()
        out = []
        for h in (0.5, 5, 9, 13, 40):
            n = self.t0 + int(h * H)
            if noisy:
                for t in ("T1", "T2", "T3", "T4", "T5", "T6"):
                    self.refuse(t, n - 1)
            out.append(self.sweep(n))
        sent = [(r["ticket"], r["event"], r["order_ref"], r["ts"]) for r in self.con.execute("SELECT * FROM events WHERE signed_by='Scheduler' ORDER BY seq")]
        return out, sent

    def test_nothing_pauses_and_every_sweep_is_the_same_with_the_refusals_and_without(self):
        quiet, noisy = self.run_both(False), self.run_both(True)
        self.assertEqual(quiet, noisy)
        self.assertTrue(quiet[1])
        for res in quiet[0]:
            self.assertEqual(set(res), {"emitted", "accepted", "duplicate", "rejected"})

    def test_the_machine_refuses_a_pause(self):
        ev = {"kind": "SWEEP_PAUSED", "scheduler": 1, "n": 3, "window_h": 1, "resumed_by": ["Head", "Human"], "rows": ["T1", "T2", "T3"]}
        self.assertIn("no circuit breaker", self.send("T1", "Scheduler", ev, self.now)["reason"])

    def test_a_file_without_the_field_is_off_too(self):
        d = folder(None)
        self.addCleanup(shutil.rmtree, d, True)
        b = json.loads((d / "BUILDER.json").read_text())
        del b["circuit_breaker"]
        (d / "BUILDER.json").write_text(json.dumps(b))
        self.assertIsNone(scheduler.file_breaker(d))
        self.assertEqual(rulesets.validate(b), [])
        self.eng.reload(d)
        self.addCleanup(self.eng.reload, self.dir)


class BothValidators(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = folder(None)
        cls.eng = XEngine(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.eng.close()
        shutil.rmtree(cls.dir, True)

    def machine(self, gate, value):
        for g, body in ALL.items():
            b = copy.deepcopy(body)
            if g == gate:
                b["circuit_breaker"] = value
            (self.dir / f"{g}.json").write_text(json.dumps(b))
        try:
            self.eng.reload(self.dir)
        except RuntimeError as e:
            return str(e)
        return ""

    def python(self, gate, value):
        return rulesets.validate(dict(copy.deepcopy(ALL[gate]), circuit_breaker=value))

    def test_both_take_the_good_ones(self):
        for v in (None, ON, {"n": 1, "window_h": 24, "resumed_by": ["Human"]}, {"resumed_by": ["Head"], "window_h": 1, "n": 99}):
            self.assertEqual((self.python("BUILDER", v), self.machine("BUILDER", v)), ([], ""), v)

    def test_both_refuse_the_bad_ones(self):
        bad = [False, True, 0, 3, "", "3", [], [3, 1], {}, {"n": 3}, {"n": 3, "window_h": 1}, dict(ON, extra=1)]
        bad += [dict(ON, n=x) for x in (0, -1, 2.5, "3", None, True, [3], 2 ** 53)] + [dict(ON, window_h=x) for x in (0, -1, 0.5, "1", None, True, [1], 2 ** 53)]
        bad += [dict(ON, resumed_by=x) for x in ([], None, "Head", ["FDE"], ["Head", "CI"], ["head"], ["Jarvis"], [None], {"Head": 1}, [["Head"]])]
        for v in bad:
            self.assertTrue([p for p in self.python("BUILDER", v) if "circuit_breaker" in p], v)
            self.assertIn("circuit_breaker", self.machine("BUILDER", v), v)

    def test_both_refuse_it_in_a_file_that_is_not_read_for_it(self):
        for v in (ON, None):
            self.assertTrue([p for p in self.python("LINT", v) if "circuit_breaker" in p], v)
            self.assertIn("circuit_breaker", self.machine("LINT", v), v)


class NoProgress(Base):
    """The counter of one row: how many sweeps have said something about it since its last evidence on this visit to the stage. Read from the log; no number is ruled, nothing acts on it."""
    breaker = None

    def count(self):
        return {r["ticket"]: r["no_progress"] for r in readapi.no_progress(self.con)}

    def test_it_counts_the_sweeps_and_starts_again_with_evidence_or_a_new_stage(self):
        self.assertEqual(self.count(), {})
        for i, h in enumerate((4, 8, 12), 1):
            self.sweep(self.t0 + h * H)
            self.sweep(self.t0 + h * H)                          # the same sweep again
            self.assertEqual(self.count()["T1"], i)
        self.send("T1", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-1", "points": ["AP1"]}, self.t0 + 13 * H)
        self.send("T2", "CI", {"kind": "PR_CLOSED_UNMERGED"}, self.t0 + 13 * H)
        self.assertEqual({t: n for t, n in self.count().items() if t in ("T1", "T2", "T3")}, {"T3": 3})
        self.sweep(self.t0 + 17 * H)
        self.assertEqual({t: n for t, n in self.count().items() if t in ("T1", "T3")}, {"T1": 1, "T3": 4})

    def test_one_sweep_with_two_words_is_one(self):
        self.sweep(self.t0 + 8 * H)
        self.assertGreater(len([k for k in self.kinds("T1") if k.startswith("STUCK")]), 1)
        self.assertEqual(self.count()["T1"], 1)
        self.send("T1", "Head", {"kind": "PIN", "reason": "x", "expires": self.t0 + 99 * H}, self.t0 + 9 * H)      # a word of somebody else is no sweep (and no evidence)
        self.assertEqual(self.count()["T1"], 1)

    def test_a_held_a_waiting_a_closed_and_a_released_row_are_not_listed(self):
        rel = XT(8)
        self.load("R1", rel)
        self.send("R1", "Head", {"kind": "CUT_STARTED", "cut": "c"}, self.t0 + H)
        self.sweep(self.t0 + 9 * H)
        self.assertIn("CUT_ALERT", self.kinds("R1"))
        self.send("T1", "Head", {"kind": "SET_HOLD", "why": "x", "release_condition": "y"}, self.t0 + 10 * H)
        self.send("T2", "Head", {"kind": "SET_WAITING_ON", "target": "#1", "since": self.t0, "set_by": "Head"}, self.t0 + 10 * H)
        self.send("T3", "Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "x"}, self.t0 + 10 * H)
        self.assertEqual(self.count(), {"T4": 1, "T5": 1, "T6": 1})

    def test_most_first_and_the_route(self):
        self.sweep(self.t0 + 4 * H)
        self.send("T1", "FDE", {"kind": "ACTIVITY", "what": "x"}, self.t0 + 5 * H)
        self.sweep(self.t0 + 8 * H)
        code, got = readapi.route(self.con, "/api/no_progress")
        self.assertEqual((code, [(r["ticket"], r["no_progress"]) for r in got["no_progress"]]), (200, [("T2", 2), ("T3", 2), ("T4", 2), ("T5", 2), ("T6", 2), ("T1", 1)]))

    def test_it_is_the_same_after_a_rebuild(self):
        self.sweep(self.t0 + 8 * H)
        was = self.count()
        ledger.rebuild(self.con, self.eng)
        self.assertEqual(self.count(), was)


class NoProgressAndThePause(Base):
    def test_the_pause_is_no_word_about_the_row(self):
        self.trip()
        self.assertEqual(readapi.no_progress(self.con), [])


if __name__ == "__main__":
    unittest.main()
