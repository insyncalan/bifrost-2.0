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


class Board(Base):

    def test_the_board_accepts_the_marker_field_and_refuses_other_values(self):
        self.assertIsNone(bw.check({"field": "marker", "value": "red"}))
        self.assertIsNone(bw.check({"field": "marker", "value": "clear"}))
        self.assertIn("unknown marker value", bw.check({"field": "marker", "value": "blue"}))


class Only(Base):
    def test_only_the_hour_5_send_back_is_red(self):
        for hour in (0, 2, 4, 6, 8):
            self.assertIsNone(bp.red_flag(hour, STOP), hour)
        self.assertEqual(bp.red_flag(5, STOP)["hour"], 5)
        for action in ("keep", "baseline", "not checked"):
            self.assertIsNone(bp.red_flag(5, {"action": action}), action)
        self.assertIsNone(bp.red_flag(5, None))

if __name__ == "__main__":
    unittest.main()
