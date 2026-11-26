"""Box 3.6 (build plan line 88): "Stage 7 Released (was 8): alert after 6 h of a cut that has not completed." (decided, Human 24-11; gates 5-8 E: one line to the Head).
Met before this file (test_stuck_rules_3_x test_3_6 / 3_6b): one alert at 6 h, never for a completed cut.
MISSING (TICKS 81, W1 by reading core.mjs:1044): a second CUT_STARTED on a ticket whose cut is open replaced it, so the open cut could never alert.
Built here: a CUT_STARTED while the ticket's cut is open (started, not done) is refused and names the open cut; after CUT_DONE a new cut starts as before (D8).
NOT built (not ruled): who may sign CUT_STARTED (core.mjs:388 Head and Scheduler; CHECKLIST.md:81 says Head); a cut on a row at 5 (S23 asserts no alert); a hold on a cut row."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
REFUSED = "the cut %s is open on this ticket: CUT_DONE first (3.6: an open cut is never replaced, so its alert is not lost)"


class OpenCut(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.n = 0
        t = XT(8)
        self.assertEqual(t.stage, 7, "the box's stage: 7 Released")
        for by, ev, ts in t.log:
            self.assertEqual(self.send(by, ev, ts)["status"], "accepted")
        self.t0 = t.ts + H

    def send(self, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": ts}, XE)

    def alerts(self):
        return [e for e in (json.loads(r[0]) for r in self.con.execute("SELECT event FROM events ORDER BY seq")) if e["kind"] == "CUT_ALERT"]

    def cut(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])["context"]["flags"]["cut"]

    def test_a_second_start_over_an_open_cut_is_refused_and_names_the_open_cut(self):
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0)["status"], "accepted")
        for by in ("Head", "Scheduler"):
            with self.subTest(by=by):
                got = self.send(by, {"kind": "CUT_STARTED", "cut": "b"}, self.t0 + H)
                self.assertEqual(got["status"], "rejected", got)
                self.assertIn("a", got["reason"].split(), got["reason"])
                self.assertEqual(got["reason"], REFUSED % "a", "Lang F2 (26-11): the exact refusal words, naming the open cut")
                self.assertEqual((self.cut()["id"], self.cut()["started"]), ("a", self.t0), "the open cut is kept as it was")

    def test_a_second_start_with_the_open_cuts_own_id_is_refused_and_keeps_its_clock(self):
        """Lang F1 (26-11, mutant M36d): the same id again must not restart the open cut (that would reset its 6 h clock)."""
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": "k1"}, self.t0)["status"], "accepted")
        for by in ("Head", "Scheduler"):
            with self.subTest(by=by):
                got = self.send(by, {"kind": "CUT_STARTED", "cut": "k1"}, self.t0 + H)
                self.assertEqual(got["status"], "rejected", got)
                self.assertEqual(got["reason"], REFUSED % "k1")
                self.assertEqual(self.cut(), {"id": "k1", "started": self.t0, "done": None}, "the open cut is kept as it was, its clock not reset")
        scheduler.run_once(self.con, self.t0 + 6 * H, XE)
        self.assertEqual([(e["cut"], e["hours"]) for e in self.alerts()], [("k1", 6)], "it alerts at 6 h from its first start")

    def test_the_open_cut_still_alerts_at_6h_after_a_second_start_was_tried(self):
        self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0)
        self.send("Head", {"kind": "CUT_STARTED", "cut": "b"}, self.t0 + H)
        scheduler.run_once(self.con, self.t0 + 6 * H - 60, XE)
        self.assertEqual(self.alerts(), [])
        scheduler.run_once(self.con, self.t0 + 6 * H, XE)
        self.assertEqual([(e["cut"], e["hours"]) for e in self.alerts()], [("a", 6)])
        scheduler.run_once(self.con, self.t0 + 9 * H, XE)
        self.assertEqual(len(self.alerts()), 1, "once")

    def test_an_alerted_cut_that_is_still_open_is_not_replaced_either(self):
        self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0)
        scheduler.run_once(self.con, self.t0 + 6 * H, XE)
        self.assertEqual(len(self.alerts()), 1)
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": "b"}, self.t0 + 7 * H)["status"], "rejected")
        self.assertEqual(self.cut()["id"], "a")

    def test_after_cut_done_a_new_cut_starts_and_alerts_at_its_own_6h(self):
        self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0)
        self.assertEqual(self.send("Head", {"kind": "CUT_DONE"}, self.t0 + H)["status"], "accepted")
        t1 = self.t0 + 2 * H
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": "b"}, t1)["status"], "accepted")
        scheduler.run_once(self.con, t1 + 6 * H - 60, XE)
        self.assertEqual(self.alerts(), [])
        scheduler.run_once(self.con, t1 + 6 * H, XE)
        self.assertEqual([e["cut"] for e in self.alerts()], ["b"])

    def test_the_same_name_after_cut_done_is_accepted_again(self):
        self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0)
        self.send("Head", {"kind": "CUT_DONE"}, self.t0 + H)
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0 + 2 * H)["status"], "accepted")


class OpenCutAtStage6(unittest.TestCase):
    def test_the_same_refusal_on_a_merged_row(self):
        t = XT(7)
        self.assertEqual(t.stage, 6)
        t.do("Head", {"kind": "CUT_STARTED", "cut": "a"})
        why = t.refused("Head", {"kind": "CUT_STARTED", "cut": "b"})
        self.assertIsNotNone(why, "a second start over an open cut must be refused")
        self.assertEqual(why, REFUSED % "a")
        self.assertEqual(t.s["flags"]["cut"]["id"], "a")


class OldLogFold(unittest.TestCase):
    """b-3-6b: the refusal acts at the door only (as core.mjs:46, :590, :605, :615 via !rs.fold). A log written before it may hold a second CUT_STARTED on an open cut:
    the rebuild folds it as it was taken then (the second replaces the first), and does not stop (ledger.py:363-365)."""
    def test_an_old_log_with_two_starts_on_an_open_cut_rebuilds_and_the_second_replaces(self):
        from test_late_old_log_25_11 import old
        con, t = old(8, ("Head", {"kind": "CUT_STARTED", "cut": "a"}), ("Head", {"kind": "CUT_STARTED", "cut": "b"}))
        self.assertEqual(t.stage, 7)
        ledger.rebuild(con, XE)
        snap = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])
        self.assertEqual((snap["context"]["flags"]["cut"]["id"], snap["context"]["flags"]["cut"]["started"], snap["context"]["flags"]["cut"]["done"]), ("b", t.ts + 120, None))
        self.assertEqual(snap["context"]["stage"], 7)
        self.assertNotIn("late", [x["what"] for x in readapi.ticket(con, "T").get("rule_changed") or []], "it folds as it was taken: nothing to list")
        self.assertEqual(self_send(con, "Head", {"kind": "CUT_STARTED", "cut": "c"}, t.ts + 9000)["status"], "rejected", "the door still refuses over the open cut b")


def self_send(con, by, ev, ts):
    return ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": "fold-new", "ts": ts}, XE)


if __name__ == "__main__":
    unittest.main()
