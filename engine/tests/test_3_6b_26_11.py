"""Box 3.6 (build plan line 88): "Stage 7 Released (was 8): alert after 6 h of a cut that has not completed."
Lang's tick read of 3.6 on 3c02ec9 (Lang-tick-3.6-3c02ec9-26-11.md, G1, LOW): M10 removes the core's CUT_ALERT done-guard (`if (c.done) throw`, core.mjs:1165 on e123dee)
and survives the whole suite. The sweep path is held by scheduler.py:397 (`not cut.get("done")`), so no test reached the core's own check.
The race: the sweep reads the row while its cut is open and owes it a CUT_ALERT at 6 h; a CUT_DONE lands between the read and the write (run_once's `between` seam);
the core must refuse the alert at the write ("the cut is done: nothing to alert"), so an alert never goes out for a completed cut.
Test only: no code is changed by this file."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600
DONE = "the cut is done: nothing to alert"


class DoneCutNeverAlerts(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.n = 0
        t = XT(8)
        self.assertEqual(t.stage, 7, "the box's stage: 7 Released")
        for by, ev, ts in t.log:
            self.assertEqual(self.send(by, ev, ts)["status"], "accepted")
        self.t0 = t.ts + H
        self.assertEqual(self.send("Head", {"kind": "CUT_STARTED", "cut": "a"}, self.t0)["status"], "accepted")

    def send(self, by, ev, ts):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": ts}, XE)

    def kinds(self):
        return [json.loads(r[0])["kind"] for r in self.con.execute("SELECT event FROM events ORDER BY seq")]

    def cut(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])["context"]["flags"]["cut"]

    def owed(self, now):
        snap = json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='T'").fetchone()[0])
        return [e for e in scheduler.due("T", scheduler.view(snap), now) if e["event"]["kind"] == "CUT_ALERT"]

    def race(self, done_ts):
        """Sweep at 6 h; CUT_DONE (at done_ts) lands between the sweep's read and its write."""
        now = self.t0 + 6 * H
        self.assertEqual(len(self.owed(now)), 1, "the open cut is owed its alert at 6 h when the sweep reads it")
        landed = []

        def between():
            if not landed:
                landed.append(self.send("Head", {"kind": "CUT_DONE"}, done_ts))
        res = scheduler.run_once(self.con, now, XE, between=between)
        self.assertEqual([x["status"] for x in landed], ["accepted"], "the CUT_DONE landed between the read and the write")
        return res

    def test_a_cut_done_between_the_sweeps_read_and_write_is_never_alerted(self):
        res = self.race(self.t0 + 6 * H - 1)
        self.assertNotIn("CUT_ALERT", self.kinds(), "an alert never goes out for a completed cut")
        self.assertEqual((res["emitted"], res["accepted"], res["rejected"]), (1, 0, 1), res)
        c = self.cut()
        self.assertEqual(c["done"], self.t0 + 6 * H - 1)
        self.assertNotIn("alerted", c, "the done cut is not marked alerted")

    def test_a_cut_done_in_the_very_second_of_the_alert_is_never_alerted(self):
        res = self.race(self.t0 + 6 * H)
        self.assertNotIn("CUT_ALERT", self.kinds())
        self.assertEqual((res["accepted"], res["rejected"]), (0, 1), res)
        self.assertNotIn("alerted", self.cut())

    def test_the_owed_envelope_sent_after_cut_done_is_refused_with_the_words(self):
        """Lang's probe (tools/probe_race.py): take the envelope from scheduler.due at 6 h, send CUT_DONE, then submit the envelope."""
        now = self.t0 + 6 * H
        envs = self.owed(now)
        self.assertEqual(len(envs), 1)
        self.assertEqual(self.send("Head", {"kind": "CUT_DONE"}, now - 60)["status"], "accepted")
        got = ledger.submit(self.con, envs[0], XE, now)
        self.assertEqual(got["status"], "rejected", got)
        self.assertEqual(got["reason"], DONE)
        self.assertNotIn("CUT_ALERT", self.kinds())
        self.assertNotIn("alerted", self.cut())

    def test_a_done_cut_that_was_already_alerted_takes_no_second_alert_and_the_done_words_come_first(self):
        now = self.t0 + 6 * H
        envs = self.owed(now)
        self.assertEqual(scheduler.run_once(self.con, now, XE)["accepted"], 1)
        self.assertEqual(self.kinds().count("CUT_ALERT"), 1)
        self.assertEqual(self.send("Head", {"kind": "CUT_DONE"}, now + 60)["status"], "accepted")
        got = self.send("Scheduler", dict(envs[0]["event"]), now + 120)
        self.assertEqual(got["status"], "rejected", got)
        self.assertEqual(got["reason"], DONE)
        self.assertEqual(self.kinds().count("CUT_ALERT"), 1, "once")


if __name__ == "__main__":
    unittest.main()
