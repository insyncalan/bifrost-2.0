"""P7-08 / P7-09 edges the base module (test_p7_08_09_alerts_step) does not pin: 7 or more, a changed set, a drop under the limit, both alerts in one tick, a broken hold row, a non-hold ticket waiting long."""
import os
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))

import test_p7_08_09_alerts_step as _m  # noqa: E402

Base, T0, H = _m.AlertsStep, _m.T0, _m.H

KINDS = lambda got: sorted(g["event"]["kind"] for g in got)


class Edge(unittest.TestCase):
    setUp = Base.setUp
    put, tick_at, sent = Base.put, Base.tick_at, Base.sent

    def leave(self, ticket):
        """Out of Rework in the column AND in the state json (a tick rebuilds the column from the json, so the base leave() alone is undone by the next tick)."""
        con = __import__("sqlite3").connect(self.path)
        (b,) = con.execute("SELECT state FROM ticket_state WHERE ticket = ?", (ticket,)).fetchone()
        st = dict(__import__("json").loads(b), sub_state=None)
        con.execute("UPDATE ticket_state SET sub_state = NULL, state = ? WHERE ticket = ?", (__import__("json").dumps(st), ticket))
        con.commit()
        con.close()
    def test_1_seven_is_a_new_state_and_a_second_message_with_count_7(self):
        for t in range(1, 7):
            self.put(str(t))
        self.tick_at(T0 + H)
        self.put("7")
        self.assertEqual(self.tick_at(T0 + 2 * H)[0]["queued"], 1)
        self.assertEqual([g["event"]["count"] for g in self.sent()], [6, 7])
        self.assertEqual([g["ticket"] for g in self.sent()], ["1", "1"])            # the over-limit alert names no ticket: the lowest Rework ticket carries it

    def test_2_same_six_twice_is_one_message_a_different_six_is_a_new_one(self):
        for t in range(1, 7):
            self.put(str(t))
        self.tick_at(T0 + H)
        self.assertEqual(self.tick_at(T0 + 2 * H), [])
        self.leave("6")
        self.put("9")                                           # still six, another set
        self.assertEqual(self.tick_at(T0 + 3 * H)[0]["queued"], 1)
        self.assertEqual(len(self.sent()), 2)

    def test_3_dropping_to_five_sends_nothing(self):
        for t in range(1, 7):
            self.put(str(t))
        self.tick_at(T0 + H)
        self.leave("6")
        self.assertEqual(self.tick_at(T0 + 2 * H), [])
        self.assertEqual(len(self.sent()), 1)

    def test_4_over_limit_and_24h_in_one_tick_are_two_messages(self):
        for t in range(1, 6):
            self.put(str(t))
        self.put("6", hold_since=T0)
        self.assertEqual(self.tick_at(T0 + 24 * H + 1), [{"step": "rework alerts", "exit": 0, "queued": 2}])
        self.assertEqual(KINDS(self.sent()), ["DECISION_WAITING_24H", "REWORK_QUEUE_OVER_LIMIT"])

    def test_5_two_holds_over_24h_are_one_message_each(self):
        self.put("11", hold_since=T0)
        self.put("12", hold_since=T0 + H)
        self.assertEqual(self.tick_at(T0 + 25 * H + 1)[0]["queued"], 2)
        self.assertEqual(sorted(g["ticket"] for g in self.sent()), ["11", "12"])

    def test_6_an_active_ticket_in_rework_for_days_sends_nothing(self):
        self.put("11")
        self.assertEqual(self.tick_at(T0 + 999 * H), [])
        self.assertEqual(self.sent(), [])

    def test_7_a_hold_without_a_time_does_not_stop_the_other_alerts(self):
        self.put("11", hold_since=T0)
        con = __import__("sqlite3").connect(self.path)
        con.execute("UPDATE ticket_state SET state = replace(state, '\"since\": %d', '\"since\": null') WHERE ticket = '11' AND state LIKE '%%hold%%'" % T0)
        con.commit()
        con.close()
        self.put("12", hold_since=T0)
        # ticket 11's hold is now unreadable; the tick must not crash, 11 is named 'not checked' and ticket 12 is still alerted
        res = self.tick_at(T0 + 25 * H)
        self.assertEqual(res[0]["exit"], 0, res)
        self.assertEqual(sorted(g["ticket"] for g in self.sent() if g["event"]["kind"] == "HOLD_TIME_NOT_CHECKED"), ["11"])
        self.assertEqual(sorted(g["ticket"] for g in self.sent() if g["event"]["kind"] == "DECISION_WAITING_24H"), ["12"], res)


del Base                                                       # so the base tests are not run twice from here


if __name__ == "__main__":
    unittest.main()
