"""Lang 25-11 02:51 (M19259), reproduced: a rule added later (a pin needs an expiry, Q4) stopped the rebuild of a log that holds an event accepted before it. A check of the WORDS of an event, or of who
may sign it, added on 25-11 is a door check: a new event is refused, one already in the log still folds. LIMIT: checks of the EVIDENCE (a merge with none, a stage typed onto a row) are not relaxed: a log
that rests on one stops (since R2, ALAN 25-11 12:47: that ticket, no longer the whole rebuild) and says where."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.common import pin_text  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, H2, XE, XT  # noqa: E402

OLD = [("Head", {"kind": "PIN", "reason": "old"}), ("Head", {"kind": "PIN", "reason": " "}), ("Head", {"kind": "PIN", "reason": "r", "expires": 1.5}),
       ("Head", {"kind": "SET_WAITING_ON", "target": "#1", "since": "soon", "set_by": "Head"}), ("Head", {"kind": "SET_HOLD", "why": " ", "release_condition": ""}),
       ("Scheduler", {"kind": "BUILDER_RELEASED", "reason": "no activity"})]


class OldLog(unittest.TestCase):
    def saved(self, step, *events):
        """A ledger file as the earlier code left it: the given events are already in the log."""
        con = db.migrate(db.connect())
        t = XT(step)
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        r = con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        for n, (by, ev) in enumerate(events):
            con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                        ("T", json.dumps(ev), by, f"old-{n}", r["ts"] + 60 * (n + 1), r["rulesets"], r["to_state"], r["to_state"]))
        return con

    def ctx(self, con):
        return json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["context"]

    def test_each_old_event_still_folds(self):
        for by, ev in OLD:
            con = self.saved(2, (by, ev))
            ledger.rebuild(con, XE)
            s = self.ctx(con)
            self.assertEqual({"PIN": bool(s["pinned"]), "SET_WAITING_ON": bool(s["waiting_on"]), "SET_HOLD": bool(s["held"]), "BUILDER_RELEASED": s["builder"] is None}[ev["kind"]], True, ev)

    def test_a_hold_over_a_hold_in_the_old_log_folds_and_the_later_words_stand_as_they_did(self):
        con = self.saved(2, ("Head", {"kind": "HOLD", "reason": "one"}), ("Head", {"kind": "HOLD", "reason": "two"}))
        ledger.rebuild(con, XE)
        self.assertEqual(self.ctx(con)["held"]["reason"], "two")

    def test_an_undated_old_pin_is_shown_as_such(self):
        con = self.saved(3, OLD[0])
        ledger.rebuild(con, XE)
        self.assertIn("no expiry", pin_text(self.ctx(con)))

    def test_the_same_events_are_refused_at_the_door(self):
        for by, ev in OLD:
            self.assertIsNotNone(XT(2).refused(by, dict(ev)), ev)
            con = self.saved(2)
            r = ledger.submit(con, {"ticket": "T", "event": dict(ev), "signed_by": by, "order_ref": "new", "ts": 1_700_900_000}, XE)
            self.assertEqual(r["status"], "rejected", ev)

    def test_an_event_cannot_claim_to_be_a_replay(self):
        for mark in ("_fold", "fold", "replay", "_replay"):
            for by, ev in OLD:
                con = self.saved(2)
                r = ledger.submit(con, {"ticket": "T", "event": dict(ev, **{mark: True}), "signed_by": by, "order_ref": "new", "ts": 1_700_900_000}, XE)
                self.assertEqual(r["status"], "rejected", (mark, ev))

    def test_what_rests_on_missing_evidence_still_stops_the_ticket(self):
        con = self.saved(4, ("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))
        was = rows(con)[0]
        ledger.rebuild(con, XE)
        mark = stopped(self, con, was)                                                       # moved with R2 (ALAN 12:47 FINAL): was RuntimeError
        self.assertEqual((mark["seq"], "no longer folds" in mark["text"]), (con.execute("SELECT max(seq) FROM events").fetchone()[0], True))
        con = self.saved(3, ("Head", {"kind": "MIGRATED", "row": 7, "legacy": {"stage": 7, "src": "x"}, "source": "x"}))
        was = rows(con)[0]
        ledger.rebuild(con, XE)
        self.assertEqual(stopped(self, con, was)["seq"], con.execute("SELECT max(seq) FROM events").fetchone()[0])  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError

    def test_a_rebuild_of_a_log_made_today_is_unchanged(self):
        con = self.saved(6)
        before = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], before)


if __name__ == "__main__":
    unittest.main()
