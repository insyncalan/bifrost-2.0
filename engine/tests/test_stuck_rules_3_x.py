"""Items 3.1 to 3.7, one test each, on the XState machine and the SQLite store: the clocks come from BUILDER.json `timers`; every alert is ONE event and ONE report line."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def store(ticket, t):
    """A database holding t's accepted events, replayed through the real submit (so the scheduler works on what the store holds)."""
    con = db.migrate(db.connect())
    for i, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{i}", "ts": ts}, XE)["status"] == "accepted"
    return con


def run_at(con, hours_after_stage_since, ticket):
    since = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (ticket,)).fetchone()[0])["context"]["stage_since"]
    return scheduler.run_once(con, since + int(hours_after_stage_since * H), XE)


def kinds(con):
    return [json.loads(r[0])["kind"] for r in con.execute("SELECT event FROM events WHERE signed_by='Scheduler' ORDER BY seq")]


class Rules(unittest.TestCase):
    def test_3_1_stage_0_over_4h_assigns_an_fde_at_once(self):
        con = store("T1", XT())
        run_at(con, 3.9, "T1")
        self.assertEqual(kinds(con), [])
        run_at(con, 4, "T1")
        self.assertEqual(kinds(con), ["UNASSIGNED_ALERT"])
        run_at(con, 9, "T1")
        self.assertEqual(kinds(con), ["UNASSIGNED_ALERT"], "once")

    def test_3_2_stage_1_counts_the_builds_per_fde_every_4h_and_names_the_gap(self):
        con = store("T1", XT(1))
        run_at(con, 4, "T1")
        self.assertEqual(kinds(con), ["BALANCE_COUNT", "READY_ESCALATED"], "R4 (ALAN 25-11 12:47): 4 h with no activity goes to wanda as a line; was the count alone (Q17)")
        states = [json.loads(r[0])["context"] for r in con.execute("SELECT snapshot FROM tickets")]
        rep = scheduler.balance(states)
        self.assertEqual((rep["target"], rep["range"], rep["waiting_in_stage_1"]), (10, [10, 15], 1))
        busy = [XT(2).s for _ in range(3)]
        self.assertEqual(scheduler.balance(busy)["below_target"], {"fde-9": 7})

    def test_3_3_stage_2_reviews_at_2h_and_5h_and_a_build_with_no_logs_is_not_stopped_at_6h(self):
        # 24-11 (Wanda 20:39, plan item 7): Building is 2 / 5 / 6 h; it was a deep dive every 6 h
        t = XT(2)
        con = store("T1", t)
        run_at(con, 1.9, "T1")
        self.assertEqual(kinds(con), [])
        run_at(con, 2, "T1")
        self.assertEqual(kinds(con), ["DEEP_DIVE", "STALLED", "CHASE"], "the review of the build output; 2 h with no evidence: stalled and chased (3.8, 3.9)")
        run_at(con, 5, "T1")
        self.assertEqual(kinds(con), ["DEEP_DIVE", "STALLED", "CHASE", "DEEP_DIVE", "CHASE"], "the second review, and the second chase (more than 2 h after the first)")
        run_at(con, 6, "T1")
        self.assertEqual(kinds(con), ["DEEP_DIVE", "STALLED", "CHASE", "DEEP_DIVE", "CHASE", "BUILD_NOT_CHECKED"], "25-11 ruling: silence alone stops nothing; the logs are missing and the Head is told")
        s = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]
        self.assertEqual((s["stage"], s["builder"] is not None), (2, True))
        self.assertIsNone(s["closed"])

    def test_3_3b_a_builder_with_recent_activity_is_not_released(self):
        t = XT(2)
        t.ts = t.s["stage_since"] + 5 * H + 1800
        t.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": "a" * 40, "size": 10})            # activity 30 minutes before the third check
        con = store("T1", t)
        for h in (2, 5, 6):
            run_at(con, h, "T1")
        self.assertEqual([k for k in kinds(con) if k in ("BUILDER_RELEASED", "STAGE_RETURN")], [])

    def test_3_4_stage_3_pr_open_checks_at_hour_0_alerts_at_2_and_super_at_4(self):
        con = store("T1", XT(3))
        for h in (0, 2, 4, 20):
            run_at(con, h, "T1")
        self.assertEqual(kinds(con).count("STUCK_CHECK"), 1, kinds(con))
        levels = [json.loads(r[0]).get("level") for r in con.execute("SELECT event FROM events WHERE signed_by='Scheduler'") if json.loads(r[0])["kind"] == "STUCK_ALERT"]
        self.assertEqual(levels, ["alert", "super"])

    def test_3_4b_stages_4_and_5_still_check_every_4h_alert_at_8h_super_at_12h(self):
        for stage in (4, 5, 6):                                         # helper steps: 5 and 6 are both stage 5
            con = store("T1", XT(stage))
            run_at(con, 4, "T1")
            run_at(con, 8, "T1")
            run_at(con, 12, "T1")
            ks = kinds(con)
            self.assertEqual(ks.count("STUCK_CHECK"), 3, (stage, ks))
            levels = [json.loads(r[0]).get("level") for r in con.execute("SELECT event FROM events WHERE signed_by='Scheduler'") if json.loads(r[0])["kind"] == "STUCK_ALERT"]
            self.assertEqual(levels, ["alert", "super"], stage)

    def test_3_5_merged_checks_at_4h_alerts_at_8h_and_super_at_12h(self):
        con = store("T1", XT(7))                                        # step 7 = Merged (stage 6): 4 / 8 / 12 h (Alan's D4; R10a 25-11 12:47)
        for h in (4, 8, 12, 30):
            run_at(con, h, "T1")
        self.assertEqual(kinds(con).count("STUCK_CHECK"), 4)      # moved with 3.5 (Wanda 26-11 09:53): was self.assertEqual(kinds(con).count("STUCK_CHECK"), 1) (a check at each 4 h step: 4, 8, 12, 30)
        self.assertEqual(kinds(con).count("STUCK_ALERT"), 2)

    def test_3_6_a_cut_that_has_not_completed_for_6h_alerts_the_head_once(self):
        t = XT(7)
        t.do("Head", {"kind": "CUT_STARTED", "cut": "v1.3.9"})
        con = store("T1", t)
        started = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]["flags"]["cut"]["started"]
        scheduler.run_once(con, started + 6 * H - 60, XE)
        self.assertNotIn("CUT_ALERT", kinds(con))
        scheduler.run_once(con, started + 6 * H, XE)
        self.assertEqual(kinds(con).count("CUT_ALERT"), 1)
        scheduler.run_once(con, started + 9 * H, XE)
        self.assertEqual(kinds(con).count("CUT_ALERT"), 1, "once")

    def test_3_6b_a_completed_cut_never_alerts(self):
        t = XT(7)
        t.do("Head", {"kind": "CUT_STARTED", "cut": "v1.3.9"})
        t.do("Head", {"kind": "CUT_DONE"})
        con = store("T1", t)
        started = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]["flags"]["cut"]["started"]
        scheduler.run_once(con, started + 20 * H, XE)
        self.assertNotIn("CUT_ALERT", kinds(con))

    def test_3_7_every_alert_is_one_event_and_one_report_line_never_silent(self):
        t = XT(4)
        con = store("T1", t)
        for h in (4, 8, 12):
            run_at(con, h, "T1")
        lines = scheduler.report_lines(con)
        n_events = con.execute("SELECT count(*) FROM events WHERE signed_by='Scheduler'").fetchone()[0]
        self.assertEqual(len(lines), n_events)
        self.assertGreaterEqual(n_events, 5)
        for seq, ticket, text in lines:
            self.assertTrue(text.startswith("ticket T1:"), text)
            self.assertNotIn("scheduler event", text, "a known kind has its own words")
        self.assertTrue(any("SUPER ALERT to the Head" in text for _, _, text in lines))
        self.assertEqual(scheduler.report_lines(con, since_seq=lines[-1][0]), [], "a report since the last seq is empty")

    def test_3_7b_every_kind_the_scheduler_can_emit_has_its_own_line(self):
        for kind in ("UNASSIGNED_ALERT", "STUCK_ALERT", "STUCK_CHECK", "BALANCE_COUNT", "DEEP_DIVE", "BUILDER_RELEASED", "STAGE_RETURN", "BUILD_NOT_CHECKED", "CUT_ALERT"):
            self.assertNotIn("scheduler event", scheduler.line({"kind": kind, "hours": 5}, "T9"), kind)

    def test_clocks_are_the_gate_files_timers(self):
        self.assertEqual(XE.config["timers"], {k: v for k, v in scheduler.file_timers().items() if k in XE.config["timers"]})
        self.assertEqual({k: XE.config["timers"][k] for k in ("stage0_assign_after_h", "alert_after_h", "super_alert_after_h", "cut_alert_after_h")}, {"stage0_assign_after_h": 4, "alert_after_h": 8, "super_alert_after_h": 12, "cut_alert_after_h": 6})


if __name__ == "__main__":
    unittest.main()
