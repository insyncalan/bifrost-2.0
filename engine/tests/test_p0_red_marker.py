"""P0 (plan R8, goal G11, ticket 1796): a ticket sent back at Build hour 5 is red in the ledger, on the board (through the BOARD_SET outbox) and as a chip on the Pipeline page.
Red clears when the ticket re-enters Build with a passing entry check. No other stop is red.
LIMIT: the board client is a fake; the real board field and option ids, and the chip word, are NOT CHECKED (the word needs Jarvis)."""
import json
import unittest
from unittest import mock

from bifrost import board_writer as bw, build_progress as bp, db, ledger, panel, red_marker

ITEMS = {"1796": "PVTI_1796"}
FIELDS = {"marker": 21}
OPTS = {"marker": {"red": "opt_red", "clear": "opt_clear"}}
STOP = {"action": "stop", "moved": False, "count": 3, "last": 3}


def env(sid, typ, ts, **extra):
    return {"ticket": "1796", "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}


class Client:
    def __init__(self):
        self.sent = []

    def __call__(self, op, pl, key):
        self.sent.append((pl["field_id"], pl["value"], key))
        return {"status": "done"}


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for e in (env("1", "TICKET_CREATED", 1000), env("2", "READY_CHECK_PASSED", 1100, body_hash="h0"), env("3", "BUILD_ENTRY_CHECKED", 1200, result="pass")):
            self.assertEqual(ledger.submit(self.con, e, writer="Builder")["status"], "accepted")

    def stop(self, hour, got=STOP, ts=2000):
        return red_marker.send_back(self.con, "1796", hour, got, ts, now=ts)

    def reenter(self, ts=3000, result="pass"):
        return red_marker.enter_build(self.con, "1796", ts, now=ts, result=result)

    def board(self, client):
        return bw.send_pending(self.con, 9000, client, ITEMS, FIELDS, options=OPTS)

    def orders(self):
        return [o for o in (json.loads(r["payload"]) for r in self.con.execute("SELECT payload FROM outbox WHERE kind = 'BOARD_SET' ORDER BY id")) if o.get("field") == "marker"]      # the per-move status orders of #530 are not the marker's

    def crash_then_retry(self, fn):
        """fn() once with the outbox write failing (a crash after the ledger commit), then again."""
        with mock.patch.object(ledger, "outbox_put", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                fn()
        return fn()

    def stop_body(self):
        r = self.con.execute("SELECT body FROM event_log WHERE ticket = '1796' AND kind = 'BUILD_STOPPED'").fetchall()
        return [json.loads(x[0]) for x in r]


class Ledger(Base):
    def test_a_send_back_at_hour_5_is_red_in_the_ledger(self):
        self.assertEqual(self.stop(5)["status"], "accepted")
        bodies = self.stop_body()
        self.assertEqual(len(bodies), 1)
        self.assertEqual(bodies[0]["red"]["hour"], 5)
        self.assertTrue(bodies[0]["red"]["reason"])
        self.assertTrue(red_marker.is_red(self.con, "1796"))
        self.assertEqual(red_marker.red_tickets(self.con), ["1796"])


class Board(Base):
    def test_a_red_ticket_is_red_on_the_board(self):
        self.stop(5)
        rows = self.orders()
        self.assertEqual(rows, [{"field": "marker", "value": "red"}])
        c = Client()
        out = self.board(c)
        self.assertEqual(out["sent"], 1)      # the marker order; the per-move status orders of #530 have no option ids in this fake and stay pending
        self.assertEqual([(f, v) for f, v, _ in c.sent], [(21, "opt_red")])

    def test_the_board_accepts_the_marker_field_and_refuses_other_values(self):
        self.assertIsNone(bw.check({"field": "marker", "value": "red"}))
        self.assertIsNone(bw.check({"field": "marker", "value": "clear"}))
        self.assertIn("unknown marker value", bw.check({"field": "marker", "value": "blue"}))


class Page(Base):
    def test_a_red_ticket_has_a_red_chip(self):
        self.stop(5)
        self.assertEqual(panel.RED_CHIP, "Red")
        self.assertEqual(panel.chip(self.con, "1796"), panel.RED_CHIP)
        self.assertEqual(panel.chips(self.con), {"1796": panel.RED_CHIP})
        self.assertIsNone(panel.chip(self.con, "9999"))


class Clear(Base):
    def test_re_entry_clears_the_red_flag(self):
        self.stop(5)
        self.assertTrue(red_marker.is_red(self.con, "1796"))
        self.board(Client())
        self.assertEqual(self.reenter()["status"], "accepted")
        c = Client()
        self.board(c)
        self.assertFalse(red_marker.is_red(self.con, "1796"))
        self.assertEqual(red_marker.red_tickets(self.con), [])
        self.assertIsNone(panel.chip(self.con, "1796"))
        self.assertEqual([(f, v) for f, v, _ in c.sent], [(21, "opt_clear")])

    def test_a_failed_entry_check_does_not_clear(self):
        self.stop(5)
        self.assertEqual(self.reenter(result="fail")["status"], "accepted")
        self.assertEqual(self.orders(), [{"field": "marker", "value": "red"}])      # no clear order
        self.assertTrue(red_marker.is_red(self.con, "1796"))
        self.assertEqual(panel.chip(self.con, "1796"), panel.RED_CHIP)

    def test_a_second_send_back_at_hour_5_is_red_again(self):
        self.stop(5)
        self.reenter()
        self.assertFalse(red_marker.is_red(self.con, "1796"))
        self.stop(5, ts=4000)
        self.assertTrue(red_marker.is_red(self.con, "1796"))


class Replay(Base):
    def test_a_crash_between_the_ledger_and_the_outbox_still_gives_one_red_order(self):
        self.crash_then_retry(lambda: self.stop(5))
        self.assertEqual(self.orders(), [{"field": "marker", "value": "red"}])
        self.assertEqual(len(self.stop_body()), 1)
        self.stop(5)      # a third try changes nothing
        self.assertEqual(self.orders(), [{"field": "marker", "value": "red"}])

    def test_a_crash_between_the_ledger_and_the_outbox_still_gives_one_clear_order(self):
        self.stop(5)
        self.crash_then_retry(lambda: self.reenter())
        self.assertEqual(self.orders(), [{"field": "marker", "value": "red"}, {"field": "marker", "value": "clear"}])
        self.reenter()
        self.assertEqual(len(self.orders()), 2)
        self.assertFalse(red_marker.is_red(self.con, "1796"))

    def test_re_entry_without_a_prior_red_queues_no_order(self):
        for sid, typ, ts, extra in (("a", "TICKET_CREATED", 1000, {}), ("b", "READY_CHECK_PASSED", 1100, {"body_hash": "h0"})):
            e = env(sid, typ, ts, **extra)
            e["ticket"] = "1797"
            self.assertEqual(ledger.submit(self.con, e, writer="Builder")["status"], "accepted")
        self.assertEqual(red_marker.enter_build(self.con, "1797", 3000, now=3000)["status"], "accepted")      # a ticket that was never red
        self.assertEqual(self.orders(), [])
        self.assertEqual(self.stop(4)["status"], "accepted")
        self.assertEqual(self.reenter(ts=3500)["status"], "accepted")
        self.assertEqual(self.orders(), [])


class Only(Base):
    def test_only_the_hour_5_send_back_is_red(self):
        for hour in (0, 2, 4, 6, 8):
            self.assertIsNone(bp.red_flag(hour, STOP), hour)
        self.assertEqual(bp.red_flag(5, STOP)["hour"], 5)
        for action in ("keep", "baseline", "not checked"):
            self.assertIsNone(bp.red_flag(5, {"action": action}), action)
        self.assertIsNone(bp.red_flag(5, None))

    def test_a_stop_at_another_hour_is_not_red_anywhere(self):
        self.assertEqual(self.stop(4)["status"], "accepted")
        self.assertFalse(red_marker.is_red(self.con, "1796"))
        self.assertNotIn("red", self.stop_body()[0])
        self.assertIsNone(panel.chip(self.con, "1796"))
        self.assertEqual(self.orders(), [])

    def test_a_step_that_does_not_stop_is_not_red_at_hour_5(self):
        self.assertIsNone(red_marker.send_back(self.con, "1796", 5, {"action": "keep"}, 2000, now=2000))
        self.assertFalse(red_marker.is_red(self.con, "1796"))


if __name__ == "__main__":
    unittest.main()
