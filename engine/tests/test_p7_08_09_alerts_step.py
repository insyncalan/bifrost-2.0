"""P7-08 (a decision waiting over 24 h -> Jarvis) and P7-09 (over 5 tickets in Rework -> Jarvis) as a tick step: the Rework rows of ticket_state go through rework.alerts and each
alert key is queued once. Offline: a temp ledger file, no gh, no network."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

T0 = 1795000000
H = 3600
STEP = "rework alerts"


class AlertsStep(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, sweep, tick
        self.dume, self.sweep, self.tick = dume, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p7-0809-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        self.dume.Gateway(self.path).close()
        self.n = 0

    def put(self, ticket, hold_since=None, sub="rework"):
        """A ticket row in stage 4 in Rework; hold_since (epoch) makes it a hold."""
        st = {"stage": 4, "sub_state": sub, "work_state": "hold" if hold_since else "active", "head": None, "since": T0, "hold": {"actor": "x", "reason": "r", "since": hold_since} if hold_since else None, "escalated_to": None}
        con = sqlite3.connect(self.path)
        con.execute("INSERT OR REPLACE INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?,?,?,?,?,?,?)",
                    (ticket, 1, 4, sub, st["work_state"], json.dumps(st), T0))
        con.commit()
        con.close()

    def leave(self, ticket):
        con = sqlite3.connect(self.path)
        con.execute("UPDATE ticket_state SET sub_state = NULL WHERE ticket = ?", (ticket,))
        con.commit()
        con.close()

    def tick_at(self, now):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.tick.main([self.path, "--now", str(now), "--repo", self.repo, "--bundles", os.path.join(self.dir.name, "b")])
        said = json.loads(out.getvalue().strip().splitlines()[-1])
        return [s for s in said["steps"] if s["step"] == STEP]

    def sent(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [json.loads(p) for (p,) in con.execute("SELECT payload FROM outbox WHERE payload LIKE '%rework-alerts%' ORDER BY id")]
        finally:
            con.close()

    def test_1_24h_exactly_is_not_over_and_just_over_is(self):
        self.put("11", hold_since=T0)
        self.assertEqual(self.tick_at(T0 + 24 * H), [])
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.tick_at(T0 + 24 * H + 1), [{"step": STEP, "exit": 0, "queued": 1}])
        got = self.sent()
        self.assertEqual((len(got), got[0]["event"]["kind"], got[0]["event"]["to"], got[0]["ticket"]), (1, "DECISION_WAITING_24H", ["Jarvis"], "11"))

    def test_2_just_under_24h_sends_nothing(self):
        self.put("11", hold_since=T0)
        self.assertEqual(self.tick_at(T0 + 24 * H - 1), [])
        self.assertEqual(self.sent(), [])

    def test_3_five_in_rework_is_quiet_six_goes_to_jarvis(self):
        for t in range(1, 6):
            self.put(str(t))
        self.assertEqual(self.tick_at(T0 + H), [])
        self.assertEqual(self.sent(), [])
        self.put("6")
        self.assertEqual(self.tick_at(T0 + 2 * H)[0]["queued"], 1)
        got = self.sent()
        self.assertEqual((len(got), got[0]["event"]["kind"], got[0]["event"]["to"], got[0]["event"]["count"]), (1, "REWORK_QUEUE_OVER_LIMIT", ["Jarvis"], 6))

    def test_4_the_same_state_twice_is_one_message(self):
        self.put("11", hold_since=T0)
        self.assertEqual(len(self.tick_at(T0 + 25 * H)), 1)
        self.assertEqual(self.tick_at(T0 + 26 * H), [])
        self.assertEqual(len(self.sent()), 1)

    def test_5_a_ticket_leaving_rework_sends_nothing_and_a_new_hold_is_a_new_key(self):
        self.put("11", hold_since=T0)
        self.tick_at(T0 + 25 * H)
        self.leave("11")
        self.assertEqual(self.tick_at(T0 + 50 * H), [])
        self.put("11", hold_since=T0 + 51 * H)                  # back in Rework with a new hold
        self.assertEqual(self.tick_at(T0 + 51 * H + 24 * H + 1)[0]["queued"], 1)
        self.assertEqual(len(self.sent()), 2)

    def test_6_a_ticket_not_in_rework_is_not_read(self):
        self.put("11", hold_since=T0, sub=None)
        self.assertEqual(self.tick_at(T0 + 99 * H), [])

    def test_7_the_messages_can_be_taken_in(self):
        self.put("11", hold_since=T0)
        self.tick_at(T0 + 25 * H)
        gw = self.dume.Gateway(self.path, now=lambda: T0 + 26 * H)
        try:
            res = gw.replay()
        finally:
            gw.close()
        self.assertEqual((res["applied"], res["rejected"]), (1, 0), res)


if __name__ == "__main__":
    unittest.main()
