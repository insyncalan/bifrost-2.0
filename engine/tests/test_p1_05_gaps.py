"""P1-05 gaps: the outbox (engine orders) and the inbox (raw GitHub events) are replayed in order. test_p1_ledger_gateway pins that each queue keeps its own order when
facts and orders arrive in step; these tests pin the rest of what Gateway.replay defines: the inbox is taken before the outbox, an item's place is its arrival (id), not its
event time, a refused item is marked and the queue behind it still moves, and a second replay takes in nothing and touches no mark. Facts of test_p1_ledger_gateway
(no GitHub, no clock, no sleep)."""
import sqlite3
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
import test_p1_ledger_gateway as p1                            # noqa: E402

T0, env = p1.T0, p1.env


class Replay(p1.Case):
    def item(self, sid, source="engine", **kw):
        e = env(ticket="2001", kind="QA_CHECK_RESULT", sid=sid, source=source, **kw)
        del e["seq"]                                               # takes the next number of its ticket when it is replayed
        return e

    def put(self, queue, e, ts=T0):
        if queue == "inbox":
            self.assertEqual(self.gw.take_in(e, ts), "queued")
        else:
            self.assertEqual(self.dume.queue_out(self.path, e, ts), "queued")

    def written(self):
        con = sqlite3.connect(self.path)
        try:
            return [tuple(r) for r in con.execute("SELECT source_id, seq FROM event_log ORDER BY id")]
        finally:
            con.close()

    def marks(self, table):
        con = sqlite3.connect(self.path)
        try:
            return [tuple(r) for r in con.execute(f"SELECT status, updated_ts FROM {table} ORDER BY id")]
        finally:
            con.close()

    def test_an_empty_inbox_and_outbox_replay_to_all_zero_and_write_nothing(self):
        self.assertEqual(self.gw.replay(), {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        self.assertEqual(self.counts(), {"event_log": 0, "ticket_state": 0, "rejected": 0, "inbox": 0, "outbox": 0})

    def test_the_inbox_is_taken_in_before_the_outbox_whatever_came_first(self):
        self.put("outbox", self.item("o1"), T0 - 50)
        self.put("outbox", self.item("o2"), T0 - 40)
        self.put("inbox", self.item("g1", source="github"), T0)
        self.put("inbox", self.item("g2", source="github"), T0 + 1)
        self.assertEqual(self.gw.replay()["applied"], 4)
        self.assertEqual(self.written(), [("g1", 1), ("g2", 2), ("o1", 3), ("o2", 4)])

    def test_an_item_takes_its_place_by_arrival_not_by_the_time_of_its_event(self):
        for i, back in ((1, 10), (2, 300), (3, 20)):
            self.put("inbox", self.item(f"g{i}", source="github", ts=T0 - back), T0 + i)
            self.put("outbox", self.item(f"o{i}", ts=T0 - back), T0 - i)
        self.assertEqual(self.gw.replay()["applied"], 6)
        self.assertEqual(self.written(), [("g1", 1), ("g2", 2), ("g3", 3), ("o1", 4), ("o2", 5), ("o3", 6)])

    def test_an_order_that_is_refused_is_marked_failed_and_the_orders_behind_it_still_go(self):
        self.put("outbox", self.item("o1"))
        self.put("outbox", self.item("o2", ts=T0 + 100_000))        # dated far ahead: an order is refused for it
        self.put("outbox", self.item("o3"))
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["rejected"], res["conflict"], res["waiting"]), (2, 1, 0, 0), res)
        self.assertEqual(self.written(), [("o1", 1), ("o3", 2)])
        self.assertEqual([s for s, _ in self.marks("outbox")], ["sent", "failed", "sent"])
        self.assertEqual(self.n("outbox", "attempts = 1"), 3)
        self.assertEqual(self.n("rejected", "reason LIKE '%in the future%'"), 1)

    def test_an_inbox_item_that_cannot_be_read_is_marked_rejected_and_the_facts_behind_it_still_go(self):
        self.put("inbox", self.item("g1", source="github"))
        con = sqlite3.connect(self.path)
        con.execute("INSERT INTO inbox (event_id, payload, received_ts, updated_ts) VALUES ('github:bad', '[1, 2]', ?, ?)", (T0 + 1, T0 + 1))
        con.commit()
        con.close()
        self.put("inbox", self.item("g3", source="github"), T0 + 2)
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["rejected"]), (2, 1), res)
        self.assertEqual(self.written(), [("g1", 1), ("g3", 2)])
        self.assertEqual([s for s, _ in self.marks("inbox")], ["done", "rejected", "done"])
        self.assertEqual(self.n("inbox", "note = 'the envelope is not an object'"), 1)

    def test_a_second_replay_takes_in_nothing_and_leaves_every_mark_and_row_as_it_was(self):
        self.put("inbox", self.item("g1", source="github"))
        self.put("outbox", self.item("o1"))
        self.put("outbox", self.item("o2", ts=T0 + 100_000))
        first = self.gw.replay()
        self.assertEqual((first["applied"], first["rejected"]), (2, 1), first)
        rows, inbox, outbox, counts = self.written(), self.marks("inbox"), self.marks("outbox"), self.counts()
        later = self.open(now=lambda: T0 + 5000)
        self.assertEqual(later.replay(), {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        self.assertEqual((self.written(), self.marks("inbox"), self.marks("outbox"), self.counts()), (rows, inbox, outbox, counts))
        self.assertEqual(self.n("outbox", "attempts = 1"), 2)


if __name__ == "__main__":
    unittest.main()
