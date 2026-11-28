"""W9-1: the daily drift check. A board that differs is fixed by an order; a GitHub event the ledger never took in is taken in; a failed read is 'not checked'."""
import unittest

from bifrost import db, drift, ledger

STREAM = [{"ticket": "T1", "source": "gh", "source_id": str(i), "event": {"type": t, **x}, "actor": "login", "role": "Builder", "ts": 1000 + i}
          for i, (t, x) in enumerate([("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {})], 1)]


class Drift(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for e in STREAM:
            ledger.submit(self.con, e)

    def orders(self):
        return self.con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def test_a_board_that_matches_has_no_difference(self):
        out = drift.run_daily(self.con, {"T1": {"status": "1 Ready for Build"}}, [], "2026-11-28", 5000)
        self.assertEqual((out["board"], out["diffs"], self.orders()), ("checked", [], 0))

    def test_a_wrong_board_status_is_fixed_by_one_order_and_a_retry_never_doubles(self):
        for _ in range(2):
            out = drift.run_daily(self.con, {"T1": {"status": "0 Backlog"}}, [], "2026-11-28", 5000)
        self.assertEqual((out["diffs"][0]["ledger"], self.orders()), ("1 Ready for Build", 1))
        drift.run_daily(self.con, {"T1": {"status": "0 Backlog"}}, [], "2026-11-29", 90000)
        self.assertEqual(self.orders(), 2)      # a drift still there the next day is ordered again: the key has the day

    def test_a_card_not_on_the_board_gets_an_order_and_a_board_only_card_is_listed_not_touched(self):
        out = drift.run_daily(self.con, {"X9": {"status": "2 Build"}}, [], "2026-11-28", 5000)
        self.assertEqual(sorted((d["ticket"], d["kind"]) for d in out["diffs"]), [("T1", "fix"), ("X9", "board_only")])
        self.assertEqual(self.orders(), 1)

    def test_a_failed_read_is_not_checked_and_orders_nothing(self):
        out = drift.run_daily(self.con, None, None, "2026-11-28", 5000)
        self.assertEqual((out["board"], out["github"], self.orders()), ("not checked", "not checked", 0))

    def test_a_github_event_the_ledger_never_took_in_is_taken_in_once(self):
        new = dict(STREAM[0], source_id="99")
        out = drift.run_daily(self.con, {}, [STREAM[0], new], "2026-11-28", 5000)
        self.assertEqual(out["taken_in"], ["gh:99"])
        self.assertEqual(drift.run_daily(self.con, {}, [new], "2026-11-28", 5001)["taken_in"], [])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0], 1)

    def test_a_rework_ticket_reads_as_the_rework_status(self):
        self.con.execute("UPDATE ticket_state SET stage = 4, sub_state = 'Rework' WHERE ticket = 'T1'")
        self.assertEqual(drift.ledger_status(self.con)["T1"], "4 Rework")


if __name__ == "__main__":
    unittest.main()
