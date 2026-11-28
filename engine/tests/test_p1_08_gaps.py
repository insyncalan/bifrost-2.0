"""P1-08 gap tests: a queue older than 15 minutes alerts (Gateway.watch, run each hour by hourly_checks.run).
Pinned elsewhere (test_p1_07_08_hourly, test_p1_ledger_gateway): 899/900/901 s, one line per queue, oldest counted, told once, cleared after a drain, inbox like outbox, a failed send retried.
Pinned here: queues are told apart, only pending items count, an empty queue is silent, the line names ledger and Dubai time, a watch that fails is reported NOT CHECKED and rolled back.
LIMIT: the line says 'for the head'; no code addresses a named person and delivery of the line is not traced.
Run: cd engine && python3 -m unittest tests.test_p1_08_gaps"""
import os
import sqlite3
import tempfile
import unittest

from bifrost import dume, hourly_checks
from tests.test_p1_ledger_gateway import env

T0 = 1_795_000_000
MIN = 60


class P108Gaps(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="p108-")
        self.addCleanup(d.cleanup)
        self.ledger = os.path.join(d.name, "l.db")
        self.sent = []
        self.gw = dume.Gateway(self.ledger, now=lambda: T0, alert=self.sent.append)
        self.addCleanup(self.gw.close)
        self.n = 0

    def put(self, table, age):
        self.n += 1
        e = env(sid=f"g-{self.n}")
        del e["seq"]
        con = dume._open(self.ledger)
        try:
            dume._queue(con, table, e, T0 - age)
        finally:
            con.close()
        return self.n

    def sql(self, q, *a):
        con = sqlite3.connect(self.ledger)
        try:
            r = con.execute(q, a).fetchall()
            con.commit()
            return r
        finally:
            con.close()

    def told(self):
        return sorted(r[0] for r in self.sql("SELECT queue FROM watch_state"))

    def test_p108_the_two_queues_are_told_apart(self):
        self.put("inbox", 20 * MIN)
        self.put("outbox", 5 * MIN)
        lines = self.gw.watch(T0)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("inbox: 1 of 1", lines[0])
        self.assertEqual(self.told(), ["inbox"])
        self.put("outbox", 30 * MIN)
        both = self.gw.watch(T0 + 1)
        self.assertEqual(len(both), 1, both)                      # the inbox is told already: only the outbox is new
        self.assertIn("outbox: 1 of 2", both[0])
        self.assertEqual(self.told(), ["inbox", "outbox"])
        self.assertEqual(self.gw.watch(T0 + 2), [])

    def test_p108_two_old_queues_give_two_lines_inbox_first_and_a_drain_clears_only_its_own(self):
        self.put("inbox", 20 * MIN)
        self.put("outbox", 25 * MIN)
        lines = self.gw.watch(T0)
        self.assertEqual([x.split(": ")[1] for x in lines], ["inbox", "outbox"])
        self.assertEqual(self.sent, lines)
        self.sql("UPDATE outbox SET status = 'sent'")
        self.assertEqual(self.gw.watch(T0 + 1), [])
        self.assertEqual(self.told(), ["inbox"])                  # the inbox stays told: no second line for it
        self.assertEqual(self.gw.watch(T0 + 2), [])

    def test_p108_only_pending_items_count_old_sent_failed_done_rejected_do_not(self):
        for t in ("inbox", "outbox"):
            for _ in range(4):
                self.put(t, 60 * MIN)
        self.sql("UPDATE inbox SET status = 'done' WHERE id IN (1, 2)")
        self.sql("UPDATE inbox SET status = 'rejected' WHERE id IN (3, 4)")
        self.sql("UPDATE outbox SET status = 'sent' WHERE id IN (1, 2)")
        self.sql("UPDATE outbox SET status = 'failed' WHERE id IN (3, 4)")
        self.assertEqual(self.gw.watch(T0), [])
        self.assertEqual(self.told(), [])
        self.put("outbox", 2 * MIN)                               # a fresh pending item beside old finished ones: still none
        self.assertEqual(self.gw.watch(T0 + 1), [])

    def test_p108_old_finished_items_are_not_in_the_count_of_the_line(self):
        self.put("outbox", 60 * MIN)
        self.put("outbox", 40 * MIN)
        self.put("outbox", 3 * MIN)
        self.sql("UPDATE outbox SET status = 'failed' WHERE id = 1")
        lines = self.gw.watch(T0)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("outbox: 1 of 2 waiting more than 15 min, the oldest 40 min", lines[0])

    def test_p108_an_empty_queue_is_silent_and_leaves_no_told_row(self):
        self.assertEqual(self.gw.watch(T0), [])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.told(), [])

    def test_p108_an_item_stamped_after_now_is_not_old(self):
        self.put("outbox", -10 * MIN)
        self.put("inbox", -2 * 3600)
        self.assertEqual(self.gw.watch(T0), [])

    def test_p108_the_line_is_one_line_naming_the_ledger_file_and_the_dubai_time(self):
        self.put("outbox", 16 * MIN)
        line = self.gw.watch(T0)[0]
        self.assertNotIn("\n", line)
        self.assertTrue(line.endswith(f"(ledger l.db, {dume.dubai(T0)})"), line)
        self.assertEqual(self.sent, [line])

    def test_p108_the_age_is_taken_at_the_time_given_not_at_the_time_of_the_item(self):
        self.put("outbox", 10 * MIN)
        self.assertEqual(self.gw.watch(T0), [])
        later = self.gw.watch(T0 + 6 * MIN)                       # 16 min old now
        self.assertEqual(len(later), 1, later)
        self.assertIn("the oldest 16 min", later[0])
        self.assertTrue(later[0].endswith(f"{dume.dubai(T0 + 6 * MIN)})"), later[0])      # the time in the line is the time given

    def test_p108_a_watch_that_cannot_send_is_reported_not_checked_and_comes_again(self):
        self.put("outbox", 20 * MIN)
        calls = []

        def alert(line):
            calls.append(line)
            if len(calls) == 1:
                raise OSError("down")
        gw = dume.Gateway(self.ledger, now=lambda: T0, alert=alert)
        self.addCleanup(gw.close)
        failed = hourly_checks.run(gw, None, {}, T0, lambda o: None, say=lambda x: None)
        queue_failed = [x for x in failed if "queue watch failed" in x]
        self.assertEqual(len(queue_failed), 1, failed)
        self.assertTrue(queue_failed[0].startswith("NOT CHECKED: queue watch failed (down)"), queue_failed)
        self.assertEqual(self.told(), [], "a send that failed leaves no told row")
        hourly_checks.run(gw, None, {}, T0 + 3600, lambda o: None, say=lambda x: None)
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(self.told(), ["outbox"])


if __name__ == "__main__":
    unittest.main()
