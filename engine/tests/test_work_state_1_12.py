"""Plan items 1.12 and X.12 (Human ruling 24-11 ~19:30, design section 10): every row has a work_state beside its stage: queued, active, waiting_on, hold, stalled,
done_pending_check. A field of the machine context (not a region, not a gate); hold and waiting_on are RECORDED by signed events, the rest is computed or written by the Scheduler.
A hold or a wait neither adds to nor resets any loop counter, and both survive a stage move. Scratch databases only."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from xhelpers import H1, POINTS, REQ, XE, XT  # noqa: E402


def hold(t, by="Head"):
    t.do(by, {"kind": "SET_HOLD", "why": "waits for the Head", "release_condition": "#1602 pushed"})


def wait(t, target="#1602 push", by="Head"):
    t.do(by, {"kind": "SET_WAITING_ON", "target": target, "since": 1700000000, "set_by": "Head"})


class TheSixStates(unittest.TestCase):
    def test_queued_then_active_on_evidence(self):
        t = XT(2)
        self.assertEqual(t.s["work_state"], "queued")                       # the builder is assigned, nothing started in this stage
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        self.assertEqual((t.stage, t.s["work_state"]), (2, "active"))       # the PR is evidence: the row is active (the stage moves only with the map and the scan)
        t.do("Head", {"kind": "HOLD", "reason": "x"})
        t.do("Head", {"kind": "RESUME"})
        self.assertEqual(t.s["work_state"], "active")

    def test_a_new_visit_to_a_stage_starts_queued(self):
        t = XT(3)
        self.assertEqual(t.s["work_state"], "active")
        t.green(H1)
        self.assertEqual(t.stage, 4)
        self.assertEqual(t.s["work_state"], "active")                        # the green checks are evidence in stage 4 too (the event that moved it)
        t2 = XT(1)
        self.assertEqual(t2.s["work_state"], "queued")

    def test_hold(self):
        t = XT(2)
        hold(t)
        self.assertEqual(t.s["work_state"], "hold")
        self.assertEqual((t.s["held"]["by"], t.s["held"]["release_condition"]), ("Head", "#1602 pushed"))
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "the push landed"})
        self.assertEqual(t.s["work_state"], "queued")

    def test_waiting_on_and_a_later_wait_replaces_the_earlier(self):
        t = XT(2)
        wait(t, "#1594")
        wait(t, "#1602 push")
        self.assertEqual((t.s["work_state"], t.s["waiting_on"]["target"]), ("waiting_on", "#1602 push"))      # row 1523: #1594, then #1602
        t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "#1602 pushed"})
        self.assertEqual(t.s["work_state"], "queued")

    def test_stalled_is_written_by_the_scheduler_and_evidence_ends_it(self):
        t = XT(2)
        t.ts += 2 * 3600                                                     # RR:133: not before the stage's 2 h
        t.do("Scheduler", {"kind": "STALLED"})
        self.assertEqual(t.s["work_state"], "stalled")
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
        self.assertEqual(t.s["work_state"], "active")

    def test_done_pending_check_is_merged_without_a_done_check(self):
        t = XT(7)
        self.assertEqual((t.stage, t.s["work_state"]), (6, "done_pending_check"))
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        self.assertNotEqual(t.s["work_state"], "done_pending_check")

    def test_the_order_when_more_than_one_could_apply(self):
        t = XT(2)
        t.ts += 2 * 3600
        t.do("Scheduler", {"kind": "STALLED"})
        wait(t)
        self.assertEqual(t.s["work_state"], "waiting_on")                    # waiting_on beats a stalled flag (the flag stays, hidden)
        hold(t)
        self.assertEqual(t.s["work_state"], "hold")                           # hold beats both
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        self.assertEqual(t.s["work_state"], "waiting_on")
        t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        self.assertEqual(t.s["work_state"], "stalled")                        # the flag was never cleared by a hold or a wait


class TheGuards(unittest.TestCase):
    def test_only_the_head_or_the_human_holds_and_releases(self):
        t = XT(2)
        for role in ("FDE", "Product Manager", "CI", "Scheduler"):
            self.assertIn("may be signed", t.refused(role, {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}), role)
        hold(t, "Human")
        for role in ("FDE", "CI"):
            self.assertIn("may be signed", t.refused(role, {"kind": "CLEAR_HOLD", "reason": "r"}), role)
        self.assertEqual(t.s["work_state"], "hold")

    def test_missing_fields_are_refused_with_the_name_of_the_field(self):
        t = XT(2)
        self.assertIn("why", t.refused("Head", {"kind": "SET_HOLD", "release_condition": "c"}))
        self.assertIn("release_condition", t.refused("Head", {"kind": "SET_HOLD", "why": "w"}))
        for missing in ("target", "since", "set_by"):
            ev = {"kind": "SET_WAITING_ON", "target": "t", "since": 1, "set_by": "Head"}
            ev.pop(missing)
            self.assertIn(missing, t.refused("Head", ev), missing)
        self.assertIn("reason", t.refused("Head", {"kind": "CLEAR_HOLD"}))
        self.assertEqual(t.s["work_state"], "queued")

    def test_a_second_hold_and_a_release_of_nothing_are_refused(self):
        t = XT(2)
        self.assertIn("not on hold", t.refused("Head", {"kind": "CLEAR_HOLD", "reason": "r"}))
        self.assertIn("not waiting", t.refused("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"}))
        hold(t)
        self.assertIn("already on hold", t.refused("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}))

    def test_a_held_or_waiting_row_is_never_stalled_and_only_stages_1_to_5_stall(self):
        t = XT(2)
        hold(t)
        self.assertIn("never stalled", t.refused("Scheduler", {"kind": "STALLED"}))
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        wait(t)
        self.assertIn("never stalled", t.refused("Scheduler", {"kind": "STALLED"}))
        self.assertIn("may be signed", XT(2).refused("FDE", {"kind": "STALLED"}))
        self.assertIn("stages 1 to 5", XT().refused("Scheduler", {"kind": "STALLED"}))        # stage 0
        self.assertIn("stages 1 to 5", XT(7).refused("Scheduler", {"kind": "STALLED"}))       # stage 6, merged

    def test_a_wrong_role_or_a_missing_field_lands_in_rejected_on_the_database(self):
        con = db.migrate(db.connect())
        t = XT(2)
        for by, ev, ts in t.log:
            ledger.submit(con, {"ticket": "T1", "event": ev, "signed_by": by, "order_ref": f"o{ts}", "ts": ts}, XE)
        n = con.execute("SELECT count(*) FROM rejected").fetchone()[0]
        r = ledger.submit(con, {"ticket": "T1", "event": {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}, "signed_by": "FDE", "order_ref": "bad1", "ts": t.ts + 10}, XE)
        r2 = ledger.submit(con, {"ticket": "T1", "event": {"kind": "SET_WAITING_ON", "target": "x"}, "signed_by": "Head", "order_ref": "bad2", "ts": t.ts + 20}, XE)
        self.assertEqual((r["status"], r2["status"]), ("rejected", "rejected"))
        self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], n + 2)


class CountersAndMoves(unittest.TestCase):
    def reds(self, t, n):
        for _ in range(n):
            t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": t.s["pr"]["head"], "cause": "timeout"})

    def test_a_hold_or_a_wait_neither_adds_to_nor_resets_a_loop_counter(self):
        t = XT(3)
        self.reds(t, 2)
        before = t.s["loops"]["3"]["attempts"]
        self.assertEqual(before, {"timeout": 2})
        hold(t)
        wait(t)
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        self.assertEqual(t.s["loops"]["3"]["attempts"], before)
        self.reds(t, 1)
        self.assertIsNotNone(t.s["loops"]["3"]["escalated"])                  # the third red still escalates: the hold changed nothing

    def test_a_stage_move_by_a_non_evidence_event_starts_the_new_visit_queued(self):
        t = XT(1)
        t.do("FDE", {"kind": "ACTIVITY", "what": "a note on the row"})
        self.assertEqual(t.s["work_state"], "active")
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        self.assertEqual((t.stage, t.s["work_state"]), (2, "queued"))        # the old stage's evidence does not carry into the new visit

    def test_the_scheduler_writing_stalled_does_not_touch_the_loop_counters(self):
        t = XT(2)                                                            # RR:133: stage 3 has no hours and never stalls (the count was two reds there)
        t.ts += 2 * 3600
        t.do("Scheduler", {"kind": "CHASE"})
        before = dict(t.s["loops"]["2"]["attempts"])
        t.do("Scheduler", {"kind": "STALLED"})
        self.assertEqual(t.s["work_state"], "stalled")
        self.assertEqual((before, t.s["loops"]["2"]["attempts"]), ({"_": 1}, {"_": 1}))

    def test_a_hold_and_a_wait_survive_a_stage_move(self):
        t = XT(3)                                                                        # DR16 (25-11): a held row moves down only (was: 2 to 3)
        hold(t)
        wait(t, "#1594")
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual(t.stage, 2)
        self.assertIsNotNone(t.s["held"])
        self.assertEqual(t.s["waiting_on"]["target"], "#1594")
        self.assertEqual(t.s["work_state"], "hold")

    def test_the_stage_is_never_changed_by_a_work_state_event(self):
        t = XT(3)
        stage = t.stage
        for role, ev in (("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"}), ("Head", {"kind": "SET_WAITING_ON", "target": "t", "since": 1, "set_by": "Head"}),
                         ("Scheduler", {"kind": "STALLED"}), ("FDE", {"kind": "ACTIVITY", "what": "a push"})):
            t.refused(role, ev)
            self.assertEqual(t.stage, stage, ev["kind"])

    def test_a_replay_of_the_log_gives_the_same_work_state_and_detail(self):
        t = XT(2)
        hold(t)
        wait(t)
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        t.do("Head", {"kind": "CLEAR_WAITING_ON", "reason": "r"})
        t.ts += 2 * 3600
        t.do("Scheduler", {"kind": "STALLED"})
        r = XT()
        for by, e, ts in t.log[1:]:
            r._st = XE.decide(r._st, by, e, ts)
        for k in ("work_state", "work_state_since", "held", "waiting_on", "stalled", "evidence_ts"):
            self.assertEqual(r.s[k], t.s[k], k)

    def test_the_activity_event_is_evidence(self):
        t = XT(2)
        self.assertEqual(t.s["work_state"], "queued")
        t.do("FDE", {"kind": "ACTIVITY", "what": "a push"})
        self.assertEqual(t.s["work_state"], "active")
        self.assertIn("what", XT(2).refused("FDE", {"kind": "ACTIVITY"}))


if __name__ == "__main__":
    unittest.main()
