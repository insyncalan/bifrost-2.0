"""W3-1b: the outbox replays in order, once each by key, and the 15 minute alert covers it (the inbox side is in test_w3_1_ledger.py).
An outage = the Dum-E client fails; the orders wait as pending rows. When it is back they go out in id order and a sent row is never sent again.
LIMIT: the client is a fake; live Dum-E is NOT CHECKED."""
import unittest

from bifrost import board_writer as bw, db, ledger

OPTS = {"status": {"1 Ready for Build": "opt_ready", "0 Backlog": "opt_backlog"}, "release": {"v1.2": "opt_12"}}
ITEMS = {"1": "PVTI_1", "2": "PVTI_2", "3": "PVTI_3"}
FIELDS = {"status": 11, "release": 12}


class Client:
    def __init__(self, down=(), always_down=False):
        self.calls, self.down, self.always_down = [], set(down), always_down

    def __call__(self, op, pl, key):
        self.calls.append(key)
        if self.always_down or key in self.down:
            raise ConnectionError("dum-e is down")
        return {"status": "done"}

    def keys(self):
        return self.calls


class OutboxReplay(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for t, key in (("1", "K1"), ("2", "K2"), ("3", "K3")):
            ledger.outbox_put(self.con, t, "BOARD_SET", {"field": "status", "value": "1 Ready for Build"}, key, 5000)
        ledger.outbox_put(self.con, "2", "BOARD_SET", {"field": "status", "value": "0 Backlog"}, "K2", 5001)      # the same key again: ignored

    def send(self, client, now):
        return bw.send_pending(self.con, now, client, ITEMS, FIELDS, options=OPTS)

    def rows(self):
        return [tuple(r) for r in self.con.execute("SELECT idem_key, status, attempts FROM outbox ORDER BY id")]

    def test_an_outage_keeps_every_order_and_the_replay_sends_them_in_id_order_once(self):
        self.assertEqual(len(self.rows()), 3)                                  # the repeated key made no fourth row
        down = Client(always_down=True)
        out = self.send(down, 5100)
        self.assertEqual((out["sent"], out["failed"], out["pending"]), (0, 3, 3))
        self.assertEqual(self.rows(), [("K1", "pending", 1), ("K2", "pending", 1), ("K3", "pending", 1)])
        back = Client()
        out = self.send(back, 5200)
        self.assertEqual(back.keys(), ["K1", "K2", "K3"])                      # id order, one call each
        self.assertEqual((out["sent"], out["pending"]), (3, 0))
        self.assertEqual(self.rows(), [("K1", "sent", 2), ("K2", "sent", 2), ("K3", "sent", 2)])

    def test_a_second_replay_sends_nothing(self):
        self.send(Client(), 5100)
        again = Client()
        out = self.send(again, 5200)
        self.assertEqual((again.keys(), out["sent"], out["pending"]), ([], 0, 0))
        self.assertEqual([r[1] for r in self.rows()], ["sent"] * 3)

    def test_a_row_that_fails_in_the_middle_stays_pending_and_only_it_is_retried(self):
        first = Client(down={"K2"})
        out = self.send(first, 5100)
        self.assertEqual(first.keys(), ["K1", "K2", "K3"])
        self.assertEqual((out["sent"], out["failed"], out["pending"]), (2, 1, 1))
        self.assertEqual(self.rows(), [("K1", "sent", 1), ("K2", "pending", 1), ("K3", "sent", 1)])
        retry = Client()
        self.send(retry, 5200)
        self.assertEqual(retry.keys(), ["K2"])                                 # same key as before: Dum-E sees one request
        self.assertEqual(self.rows(), [("K1", "sent", 1), ("K2", "sent", 2), ("K3", "sent", 1)])

    def test_the_alert_fires_for_the_outbox_once_after_15_minutes_and_clears_when_it_is_empty(self):
        self.assertEqual(ledger.queue_alerts(self.con, 5000 + 899), [])
        self.assertEqual(ledger.queue_alerts(self.con, 5000 + 901), ["outbox"])      # created_ts of the oldest pending row counts
        self.assertEqual(ledger.queue_alerts(self.con, 5000 + 1200), [])            # told once
        self.send(Client(), 6000)
        self.assertEqual(ledger.queue_alerts(self.con, 6001), [])                    # empty: the alert is cleared ...
        ledger.outbox_put(self.con, "1", "BOARD_SET", {"field": "release", "value": "v1.2"}, "K4", 7000)
        self.assertEqual(ledger.queue_alerts(self.con, 7000 + 901), ["outbox"])      # ... so a new backlog alerts again


if __name__ == "__main__":
    unittest.main()
