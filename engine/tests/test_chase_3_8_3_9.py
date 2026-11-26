"""Plan items 3.8 and 3.9 (Human ruling 24-11 ~19:30; design 10.2, 10.4, 10.5): only a stalled row (or a queued one past the quiet time) is chased; a hold, a wait, an active row and a
merged row are listed with their reason and never chased; STALLED is the Scheduler's, a hold pauses the quiet clock, counters are untouched by a hold or a wait.
LIMIT: only stage 2 has a ruled quiet time (2 h); no other stage ever stalls until a value is put in BUILDER.json. Scratch databases only."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, rulesets, scheduler  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

H = 3600


def due(t, after):
    return [e["event"]["kind"] for e in scheduler.due("T", t.s, t.s["stage_since"] + int(after)) if e["event"]["kind"] in ("STALLED", "CHASE")]


def at(t, sec, by, ev):
    t.ts = t.s["stage_since"] + int(sec) - 60                              # XT.do adds 60 s
    t.do(by, ev)


def hold(t, sec=60):
    at(t, sec, "Head", {"kind": "SET_HOLD", "why": "waits for the push", "release_condition": "#1602 pushed"})


def wait(t, target, sec=60):
    at(t, sec, "Head", {"kind": "SET_WAITING_ON", "target": target, "since": 1, "set_by": "Head"})


class Boundaries(unittest.TestCase):
    def test_a_queued_row_stalls_and_is_chased_at_2_h_not_a_second_before(self):
        t = XT(2)
        self.assertEqual(due(t, 2 * H - 1), [])
        self.assertEqual(due(t, 2 * H), ["STALLED", "CHASE"])

    def test_an_active_row_is_quiet_from_its_last_evidence(self):
        t = XT(2)
        at(t, 1 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertEqual((t.s["work_state"], due(t, 3 * H - 1), due(t, 3 * H)), ("active", [], ["STALLED", "CHASE"]))

    def test_new_evidence_after_a_chase_starts_the_clock_again(self):
        t = XT(2)
        for k in ("STALLED", "CHASE"):
            at(t, 2 * H, "Scheduler", {"kind": k})
        self.assertEqual(due(t, 2.5 * H), [])                                # chased already
        at(t, 3 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertEqual((due(t, 5 * H - 1), due(t, 5 * H)), ([], ["STALLED", "CHASE"]))

    def test_after_the_second_chase_the_head_has_it_and_no_more_chases_go_out(self):
        t = XT(2)
        for k in ("STALLED", "CHASE"):
            at(t, 2 * H, "Scheduler", {"kind": k})
        self.assertEqual((due(t, 4 * H - 1), due(t, 4 * H)), ([], ["CHASE"]))
        at(t, 4 * H, "Scheduler", {"kind": "CHASE"})
        self.assertIsNotNone(t.s["loops"]["2"]["escalated"])
        for h in (4, 6, 20, 200):                                             # asked of the rule itself: from 6 h the third check also releases the builder
            self.assertEqual(scheduler.stalled_and_chase("T", t.s, t.s["stage_since"] + h * H), [], h)

    def test_a_stage_with_no_ruled_quiet_time_never_stalls_here(self):
        for step in (0, 1, 3, 4, 5, 6, 7, 8):
            self.assertEqual(due(XT(step), 500 * H), [], step)

    def test_the_quiet_time_is_the_files(self):
        self.assertEqual(scheduler.file_stall_after(), {2: 2})
        t = XT(2)
        got = lambda h, rule: [e["event"]["kind"] for e in scheduler.stalled_and_chase("T", t.s, t.s["stage_since"] + h * H, rule)]
        self.assertEqual((got(4, {2: 5}), got(5, {2: 5}), got(500, {})), ([], ["STALLED", "CHASE"], []))
        for bad in ({"0": 2}, {"6": 2}, {"2": 0}, {"2": True}, {"2": "2"}, [2]):
            rs = copy.deepcopy(rulesets.load_all()["BUILDER"])
            rs["stall_after_h"] = bad
            self.assertTrue(any("stall_after_h" in p for p in rulesets.validate(rs)), bad)


class HoldAndWait(unittest.TestCase):
    def test_a_held_and_a_waiting_row_are_never_stalled_or_chased(self):
        for make in (hold, lambda t: wait(t, "#1602 push")):
            t = XT(2)
            make(t)
            self.assertEqual(due(t, 100 * H), [])
            self.assertIn("never chased", t.refused("Scheduler", {"kind": "CHASE"}))
            self.assertIn("never stalled", t.refused("Scheduler", {"kind": "STALLED"}))

    def test_a_held_row_stored_before_work_state_existed_is_not_chased_and_reads_hold(self):
        s = copy.deepcopy(XT(2).s)
        for k in ("work_state", "evidence_ts", "waiting_on"):
            s.pop(k)
        s["held"] = {"reason": "old hold", "since": 1}
        self.assertEqual(scheduler.stalled_and_chase("T", s, s["stage_since"] + 50 * H), [])
        self.assertEqual(scheduler.state_line("T", s), "T: 2 Building · hold (no role recorded, old hold)")

    def test_an_active_row_is_refused_a_chase_by_the_machine_too(self):
        t = XT(2)
        at(t, 60, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertIn("active is never chased", t.refused("Scheduler", {"kind": "CHASE"}))

    def test_a_hold_pauses_the_quiet_clock_and_a_wait_does_not(self):
        for set_, clear in (("SET_HOLD", "CLEAR_HOLD"), ("HOLD", "RESUME")):
            t = XT(2)
            at(t, 1 * H, "Head", {"kind": set_, "why": "w", "release_condition": "c", "reason": "w"})
            at(t, 6 * H, "Head", {"kind": clear, "reason": "r"})               # 5 h held: 2 h of quiet is at 7 h
            self.assertEqual((due(t, 7 * H - 1), due(t, 7 * H)), ([], ["STALLED", "CHASE"]), set_)
        w = XT(2)
        wait(w, "#1594", 1 * H)
        at(w, 1.5 * H, "Head", {"kind": "CLEAR_WAITING_ON", "reason": "done"})
        self.assertEqual((due(w, 2 * H - 1), due(w, 2 * H)), ([], ["STALLED", "CHASE"]))

    def test_a_hold_before_the_evidence_is_not_taken_off_twice(self):
        t = XT(2)
        hold(t, 0.5 * H)
        at(t, 1 * H, "Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        at(t, 2 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertEqual((due(t, 4 * H - 1), due(t, 4 * H)), ([], ["STALLED", "CHASE"]))

    def test_a_hold_or_a_wait_leaves_the_chase_count_as_it_was(self):
        t = XT(2)
        for k in ("STALLED", "CHASE"):
            at(t, 2 * H, "Scheduler", {"kind": k})
        before = copy.deepcopy(t.s["loops"]["2"])
        hold(t, 2.1 * H)
        wait(t, "#1", 2.2 * H)
        at(t, 2.3 * H, "Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        at(t, 2.4 * H, "Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        self.assertEqual(t.s["loops"]["2"], before)

    def test_a_stale_view_cannot_stall_a_row_that_has_moved(self):
        t = XT(1)
        self.assertIn("stalled for stage 2", t.refused("Scheduler", {"kind": "STALLED", "stage": 2}))


class TheReport(unittest.TestCase):
    def db(self, rows):
        con = db.migrate(db.connect())
        for ticket, t in rows.items():
            for n, (by, ev, ts) in enumerate(t.log):
                assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        return con

    def test_one_row_per_work_state_all_listed_only_stalled_or_queued_past_the_time_chased(self):
        rows = {"queued": XT(2), "active": XT(2), "wait": XT(2), "held": XT(2), "stalled": XT(2), "fresh": XT(2)}
        now = rows["queued"].s["stage_since"] + 3 * H
        at(rows["active"], 2.5 * H, "FDE", {"kind": "ACTIVITY", "what": "a push"})
        wait(rows["wait"], "#1602 push")
        hold(rows["held"])
        at(rows["stalled"], 2 * H, "Scheduler", {"kind": "STALLED"})
        at(rows["fresh"], 2.9 * H, "FDE", {"kind": "ACTIVITY", "what": "a build line"})
        con = self.db(rows)
        got = {t: (line, chased) for t, line, chased in scheduler.build_activity(con, now)}
        self.assertEqual({t: c for t, (_, c) in got.items()}, {"queued": True, "active": False, "wait": False, "held": False, "stalled": True, "fresh": False})
        self.assertEqual(got["held"][0], "held: 2 Building · hold (Head, waits for the push)")
        self.assertEqual(got["wait"][0], "wait: 2 Building · waiting_on #1602 push")
        self.assertEqual(got["active"][0], "active: 2 Building · active")
        self.assertNotIn("no output", " ".join(l for l, _ in got.values()))
        scheduler.run_once(con, now, XE)                                   # the sweep sends exactly the chases the report names
        sent = {r[0] for r in con.execute("SELECT ticket FROM events WHERE json_extract(event, '$.kind')='CHASE'")}
        self.assertEqual(sent, {t for t, (_, c) in got.items() if c})
        self.assertEqual(scheduler.run_once(con, now, XE)["accepted"], 0)    # a second sweep at the same time adds nothing

    def test_done_pending_check_is_merged_and_is_listed_and_never_chased(self):      # BP:90 (25-11, Lang 3a-8); it was left out of the report
        con = self.db({"m": XT(7)})
        self.assertEqual(scheduler.build_activity(con, 2_000_000_000), [("m", "m: 6 Merged · done_pending_check", False)])
        self.assertIn("6 Merged · done_pending_check", scheduler.state_line("m", XT(7).s))

    def test_the_row_1523_case(self):
        t = XT(2)                                                            # held by the Head, waits #1594, then the #1602 push: reported as held, not chased
        wait(t, "#1594", 600)
        hold(t, 700)
        wait(t, "#1602 push", 900)
        con = self.db({"1523": t})
        self.assertEqual(scheduler.build_activity(con, t.s["stage_since"] + 9 * H), [("1523", "1523: 2 Building · hold (Head, waits for the push, waits #1602 push)", False)])
        res = scheduler.run_once(con, t.s["stage_since"] + 9 * H, XE)
        self.assertEqual(res["emitted"], 0)


if __name__ == "__main__":
    unittest.main()
