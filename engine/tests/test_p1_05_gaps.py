"""P1-05 gaps: the outbox (engine orders) and the inbox (raw GitHub events) are replayed in order. test_p1_ledger_gateway pins that each queue keeps its own order when
facts and orders arrive in step; these tests pin the rest of what Gateway.replay defines: the inbox is taken before the outbox, an item's place is its arrival (id), not its
event time, a refused item is marked and the queue behind it still moves, and a second replay takes in nothing and touches no mark. Facts of test_p1_ledger_gateway
(no GitHub, no clock, no sleep)."""
import signal
import sqlite3
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
import test_p1_ledger_gateway as p1                            # noqa: E402

T0, env = p1.T0, p1.env


REPLAY_SECONDS = 5


class Replay(p1.Case):
    def replay(self, gw=None):
        """One replay that must end: a replay that never drains its queue fails the test with a text instead of hanging the run."""
        def stuck(*_):
            self.fail(f"replay did not end in {REPLAY_SECONDS} s: it keeps taking the same pending item instead of moving on")
        old = signal.signal(signal.SIGALRM, stuck)
        signal.alarm(REPLAY_SECONDS)
        try:
            return (gw or self.gw).replay()
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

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
        self.assertEqual(self.replay(), {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        self.assertEqual(self.counts(), {"event_log": 0, "ticket_state": 0, "rejected": 0, "inbox": 0, "outbox": 0})

    def test_the_inbox_is_taken_in_before_the_outbox_whatever_came_first(self):
        self.put("outbox", self.item("o1"), T0 - 50)
        self.put("outbox", self.item("o2"), T0 - 40)
        self.put("inbox", self.item("g1", source="github"), T0)
        self.put("inbox", self.item("g2", source="github"), T0 + 1)
        self.assertEqual(self.replay()["applied"], 4)
        self.assertEqual(self.written(), [("g1", 1), ("g2", 2), ("o1", 3), ("o2", 4)])

    def test_an_item_takes_its_place_by_arrival_not_by_the_time_of_its_event(self):
        for i, back in ((1, 10), (2, 300), (3, 20)):
            self.put("inbox", self.item(f"g{i}", source="github", ts=T0 - back), T0 + i)
            self.put("outbox", self.item(f"o{i}", ts=T0 - back), T0 - i)
        self.assertEqual(self.replay()["applied"], 6)
        self.assertEqual(self.written(), [("g1", 1), ("g2", 2), ("g3", 3), ("o1", 4), ("o2", 5), ("o3", 6)])

    def test_an_order_that_is_refused_is_marked_failed_and_the_orders_behind_it_still_go(self):
        self.put("outbox", self.item("o1"))
        self.put("outbox", self.item("o2", ts=T0 + 100_000))        # dated far ahead: an order is refused for it
        self.put("outbox", self.item("o3"))
        res = self.replay()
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
        res = self.replay()
        self.assertEqual((res["applied"], res["rejected"]), (2, 1), res)
        self.assertEqual(self.written(), [("g1", 1), ("g3", 2)])
        self.assertEqual([s for s, _ in self.marks("inbox")], ["done", "rejected", "done"])
        self.assertEqual(self.n("inbox", "note = 'the envelope is not an object'"), 1)

    def test_a_second_replay_takes_in_nothing_and_leaves_every_mark_and_row_as_it_was(self):
        self.put("inbox", self.item("g1", source="github"))
        self.put("outbox", self.item("o1"))
        self.put("outbox", self.item("o2", ts=T0 + 100_000))
        first = self.replay()
        self.assertEqual((first["applied"], first["rejected"]), (2, 1), first)
        rows, inbox, outbox, counts = self.written(), self.marks("inbox"), self.marks("outbox"), self.counts()
        later = self.open(now=lambda: T0 + 5000)
        self.assertEqual(self.replay(later), {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        self.assertEqual((self.written(), self.marks("inbox"), self.marks("outbox"), self.counts()), (rows, inbox, outbox, counts))
        self.assertEqual(self.n("outbox", "attempts = 1"), 2)

    def test_a_fact_dated_ahead_is_counted_as_waiting_stays_pending_and_is_taken_in_when_it_is_due(self):
        self.put("inbox", self.item("g1", source="github"), T0)
        self.put("inbox", self.item("g2", source="github", ts=T0 + 100_000), T0 + 1)
        self.put("inbox", self.item("g3", source="github"), T0 + 2)
        res = self.replay()
        self.assertEqual(res, {"applied": 2, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 1})
        self.assertEqual(self.written(), [("g1", 1), ("g3", 2)])
        self.assertEqual(self.marks("inbox"), [("done", T0), ("pending", T0 + 1), ("done", T0)])
        self.assertEqual((self.n("rejected"), self.n("inbox", "note IS NOT NULL")), (0, 0))
        later = self.open(now=lambda: T0 + 200_000)
        self.assertEqual(self.replay(later), {"applied": 1, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        self.assertEqual(self.written(), [("g1", 1), ("g3", 2), ("g2", 3)])
        self.assertEqual(self.marks("inbox"), [("done", T0), ("done", T0 + 200_000), ("done", T0)])

    def test_an_item_whose_number_is_not_the_next_is_a_conflict_marked_rejected_or_failed_and_listed(self):
        self.put("inbox", dict(self.item("g1", source="github"), seq=5), T0 - 100)
        self.put("outbox", dict(self.item("o1"), seq=7), T0 - 100)
        self.put("outbox", self.item("o2"), T0 - 99)
        res = self.replay()
        self.assertEqual(res, {"applied": 1, "duplicate": 0, "rejected": 0, "conflict": 2, "waiting": 0})
        self.assertEqual(self.written(), [("o2", 1)])
        self.assertEqual(self.marks("inbox"), [("rejected", T0)])
        self.assertEqual(self.marks("outbox"), [("failed", T0), ("sent", T0)])
        self.assertEqual(self.n("outbox", "attempts = 1"), 2)
        self.assertEqual(self.n("rejected", "reason LIKE '%seq 5 is not the next one, the last event is 0%'"), 1)
        self.assertEqual(self.n("rejected", "reason LIKE '%seq 7 is not the next one%'"), 1)
        self.assertEqual(self.n("inbox", "note LIKE '%seq 5 is not the next one%'"), 1)

    def test_a_replay_by_a_writer_that_is_not_dume_answers_refused_with_zero_counts_and_touches_no_mark(self):
        self.put("inbox", self.item("g1", source="github"), T0 - 100)
        self.put("outbox", self.item("o1"), T0 - 100)
        before = (self.marks("inbox"), self.marks("outbox"), self.counts(), self.n("outbox", "attempts = 0"))
        res = self.replay(self.open(writer="Other"))
        self.assertEqual({k: v for k, v in res.items() if k != "refused"}, {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        self.assertIn("IR-2", res["refused"])
        self.assertIn("'Other'", res["refused"])
        self.assertEqual((self.marks("inbox"), self.marks("outbox"), self.counts(), self.n("outbox", "attempts = 0")), before)
        self.assertEqual(self.marks("inbox") + self.marks("outbox"), [("pending", T0 - 100)] * 2)
        self.assertNotIn("refused", self.replay())

    def test_updated_ts_is_the_replay_time_for_rows_that_are_marked_and_is_left_alone_for_rows_that_wait(self):
        self.put("inbox", self.item("g1", source="github"), T0 - 500)
        self.put("inbox", self.item("g2", source="github", ts=T0 + 100_000), T0 - 400)
        self.put("outbox", self.item("o1"), T0 - 300)
        self.put("outbox", self.item("o2", ts=T0 + 100_000), T0 - 200)
        self.assertEqual(self.marks("inbox") + self.marks("outbox"), [("pending", T0 - 500), ("pending", T0 - 400), ("pending", T0 - 300), ("pending", T0 - 200)])
        res = self.replay(self.open(now=lambda: T0 + 7))
        self.assertEqual((res["applied"], res["rejected"], res["waiting"]), (2, 1, 1), res)
        self.assertEqual(self.marks("inbox"), [("done", T0 + 7), ("pending", T0 - 400)])
        self.assertEqual(self.marks("outbox"), [("sent", T0 + 7), ("failed", T0 + 7)])

    def test_a_queued_item_whose_event_is_already_in_the_ledger_with_the_same_content_is_marked_done_or_sent_and_counted_duplicate(self):
        for queue, source, ok in (("inbox", "github", "done"), ("outbox", "engine", "sent")):
            with self.subTest(queue=queue):
                e = env(ticket="3001" if queue == "inbox" else "3002", seq=1, sid=f"dup-{queue}", source=source)
                self.assertEqual(self.gw.append(e)["status"], "accepted")      # the ledger holds it already (written another way)
                self.put(queue, dict(e))                                       # the same envelope, same content, queued after
                res = self.replay()
                self.assertEqual((res["applied"], res["duplicate"], res["rejected"], res["conflict"]), (0, 1, 0, 0), res)
                self.assertEqual([s for s, _ in self.marks(queue)], [ok])
                self.assertEqual(self.n(queue, "status = 'pending'"), 0)
                self.assertEqual(self.n("event_log", f"source_id = 'dup-{queue}'"), 1)


if __name__ == "__main__":
    unittest.main()
