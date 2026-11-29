"""P0 piece 1 (AP1, AP2, AP5, AP6): every ledger move queues its board order in the same step. Fakes only: no live board, no real message."""
import unittest

from bifrost import board_writer, drift
from bifrost.board_queue import queue_move
from tests.p0_helpers import FIELDS, ITEMS, OPTS, Fake, Notifier, mem, move, orders


class PerMove(unittest.TestCase):
    def test_a_move_queues_its_board_order_in_the_same_step(self):
        con = mem()
        move(con, "T1", 0)
        self.assertEqual([(t, o["field"], o["value"]) for t, o, _ in orders(con)], [("T1", "status", "0 Backlog")])
        move(con, "T1", 1)
        self.assertEqual([(t, o["field"], o["value"]) for t, o, _ in orders(con)], [("T1", "status", "0 Backlog"), ("T1", "status", "1 Ready for Build")])

    def test_a_refused_event_and_a_move_that_keeps_the_status_queue_nothing(self):
        con = mem()
        move(con, "T1", 0)
        self.assertEqual(move(con, "T1", 3)["status"], "rejected")
        self.assertEqual(len(orders(con)), 1)


class Agree(unittest.TestCase):
    def test_board_equals_ledger_after_a_full_read(self):
        con = mem()
        for t, upto in (("T1", 7), ("T2", 4)):
            for n in range(upto):
                move(con, t, n)
        fake = Fake()
        board_writer.send_pending(con, 5, fake, ITEMS, FIELDS, options=OPTS)
        inv = {v: k for k, v in OPTS["status"].items()}
        board = {t: {"status": inv[fake.board[ITEMS[t]][FIELDS["status"]]], "release": None} for t in ITEMS}
        self.assertEqual(drift.compare(drift.ledger_status(con), board), [])
        self.assertEqual(board["T1"]["status"], "6 Released")


class Refuse(unittest.TestCase):
    def test_a_missing_id_is_refused_with_its_reason(self):
        for items, fields, opts, why in (({}, FIELDS, OPTS, "no item id"), (ITEMS, {}, OPTS, "no field id for status"), (ITEMS, FIELDS, {"status": {}}, "no option id for status 0 Backlog")):
            con = mem()
            move(con, "T1", 0)
            fake, note = Fake(), Notifier()
            out = board_writer.send_pending(con, 5, fake, items, fields, options=opts, notifier=note)
            self.assertEqual(fake.calls, [])
            self.assertEqual(note.msgs, [("T1", why)])
            self.assertEqual(out["failed"], 1)
            self.assertEqual(con.execute("SELECT status FROM outbox").fetchone()[0], "pending")


class Idem(unittest.TestCase):
    def test_the_same_move_is_queued_once(self):
        con = mem()
        move(con, "T1", 0)
        self.assertEqual(move(con, "T1", 0)["status"], "duplicate")
        self.assertEqual(len(orders(con)), 1)

    def test_the_same_move_twice_is_one_order(self):
        con = mem()
        move(con, "T1", 0)
        move(con, "T1", 1)
        seq = con.execute("SELECT MAX(seq) FROM event_log WHERE ticket = 'T1'").fetchone()[0]
        self.assertEqual([k for _, _, k in orders(con)][-1], "BOARD_SET:T1:status:seq%d" % seq, "the key names the ticket, the field and the ledger seq of the move")
        for _ in range(2):      # the same move replayed straight into the hook: the key is already there
            self.assertFalse(queue_move(con, "T1", seq, "0 Backlog", 1, None, 1000))
        self.assertEqual([(o["value"], k) for _, o, k in orders(con)][-1], ("1 Ready for Build", "BOARD_SET:T1:status:seq%d" % seq))
        self.assertEqual(len(orders(con)), 2)

    def test_the_same_status_with_a_new_seq_is_no_order(self):
        con = mem()
        move(con, "T1", 0)
        move(con, "T1", 1)
        seq = con.execute("SELECT MAX(seq) FROM event_log WHERE ticket = 'T1'").fetchone()[0]
        before = orders(con)
        self.assertFalse(queue_move(con, "T1", seq + 1, "1 Ready for Build", 1, None, 1000))
        self.assertEqual(orders(con), before)
        self.assertEqual(before[-1][2], "BOARD_SET:T1:status:seq%d" % seq, "the earlier order keeps the seq of its own move")

    def test_a_changed_status_is_one_order(self):
        con = mem()
        move(con, "T1", 0)
        move(con, "T1", 1)
        seq = con.execute("SELECT MAX(seq) FROM event_log WHERE ticket = 'T1'").fetchone()[0]
        self.assertTrue(queue_move(con, "T1", seq + 1, "1 Ready for Build", 2, None, 1000))
        self.assertEqual([(o["value"], k) for _, o, k in orders(con)][-1], ("2 Build", "BOARD_SET:T1:status:seq%d" % (seq + 1)))
        self.assertEqual(len(orders(con)), 3)


if __name__ == "__main__":
    unittest.main()
