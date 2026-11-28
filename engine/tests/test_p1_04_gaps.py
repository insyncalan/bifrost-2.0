"""P1-04 gap tests: compare-and-append (an append whose expected seq is stale is refused). The first tests of the row are test_stale_* in test_p1_ledger_gateway.
These pin what those leave open: the exact reason text, what a refused call does not touch (backup, decider, rejected table), the order of the checks, and the next try."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from tests.test_p1_ledger_gateway import Case, env, T0  # noqa: E402


class P104Gaps(Case):
    def backup_bytes(self):
        with open(self.path + ".backup.jsonl", "rb") as f:
            return f.read()

    def test_the_conflict_reason_names_the_event_the_ticket_the_wanted_seq_and_the_last_event(self):
        self.gw.append(env())
        got = self.gw.append(env(seq=5, sid="x9"))
        self.assertEqual(got, {"status": "conflict", "last_seq": 1,
                               "reason": "event 'engine:x9' of ticket 1712: seq 5 is not the next one, the last event is 1: nothing was written"})

    def test_a_conflict_cuts_a_long_event_id_to_120_and_a_long_ticket_to_40_characters(self):
        t = "T" * 60
        self.gw.append(env(ticket=t))
        got = self.gw.append(env(ticket=t, seq=4, sid="s" * 200))
        self.assertEqual(got["status"], "conflict", got)
        self.assertIn(repr(("engine:" + "s" * 200)[:120]), got["reason"])
        self.assertNotIn("s" * 114, got["reason"])
        self.assertIn(" of ticket " + "T" * 40 + ":", got["reason"])
        self.assertNotIn("T" * 41, got["reason"])

    def test_a_conflict_on_a_ticket_with_no_events_says_the_last_event_is_0_and_writes_nothing(self):
        got = self.gw.append(env(seq=2))
        self.assertEqual((got["status"], got["last_seq"]), ("conflict", 0), got)
        self.assertIn("the last event is 0", got["reason"])
        self.assertEqual(self.counts(), {"event_log": 0, "ticket_state": 0, "rejected": 0, "inbox": 0, "outbox": 0})
        self.assertIsNone(self.gw.state("1712"))

    def test_a_conflict_has_no_rejected_id_and_leaves_the_rejected_list_empty(self):
        self.gw.append(env())
        got = self.gw.append(env(seq=7, sid="far"))
        self.assertNotIn("rejected_id", got)
        self.assertNotIn("backup_error", got)
        self.assertEqual(self.n("rejected"), 0)

    def test_a_conflict_does_not_add_a_line_to_the_backup_file(self):
        self.gw.append(env())
        before = self.backup_bytes()
        self.gw.append(env(seq=9, sid="far"))
        self.assertEqual(self.backup_bytes(), before)
        self.assertEqual(self.gw.verify_backup(), [])

    def test_a_conflict_never_asks_the_decider(self):
        asked = []

        def decide(state, e):
            asked.append(e["seq"])
            return self.dume.fold(state, e)
        gw = self.open(decide=decide)
        gw.append(env())
        self.assertEqual(asked, [1])
        gw.append(env(seq=4, sid="far"))
        gw.append(env(seq=1, sid="again"))
        self.assertEqual(asked, [1])

    def test_seq_is_counted_per_ticket_another_tickets_events_do_not_make_it_stale(self):
        self.gw.append(env(ticket="1712"))
        self.gw.append(env(ticket="1712", seq=2, kind="HOLD_SET"))
        self.assertEqual(self.gw.append(env(ticket="1800"))["status"], "accepted")
        got = self.gw.append(env(ticket="1800", seq=3, sid="1800-far"))
        self.assertEqual((got["status"], got["last_seq"]), ("conflict", 1), got)
        self.assertEqual(self.gw.last_seq("1712"), 2)

    def test_a_seq_of_the_past_other_than_2_is_stale_too_and_seq_1_on_a_ticket_with_events_is_stale(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        self.gw.append(env(seq=3, kind="HOLD_CLEARED"))
        for seq in (1, 3):
            with self.subTest(seq=seq):
                got = self.gw.append(env(seq=seq, sid=f"late-{seq}"))
                self.assertEqual((got["status"], got["last_seq"]), ("conflict", 3), got)
        self.assertEqual(self.n("event_log"), 3)

    def test_the_refused_event_id_is_not_remembered_the_same_event_with_the_right_seq_is_accepted(self):
        self.gw.append(env())
        late = env(seq=5, sid="retry-me")
        self.assertEqual(self.gw.append(late)["status"], "conflict")
        got = self.gw.append(dict(late, seq=2))
        self.assertEqual((got["status"], got["seq"]), ("accepted", 2), got)
        self.assertEqual(self.gw.append(dict(late, seq=2))["status"], "duplicate")

    def test_the_same_event_id_with_other_content_is_rejected_under_ir3_before_the_seq_is_compared(self):
        self.gw.append(env())
        got = self.gw.append(env(sid="1712-1", kind="HOLD_SET", seq=9))
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("IR-3", got["reason"])
        self.assertEqual(self.n("rejected"), 1)

    def test_a_seq_that_is_not_a_whole_number_from_1_is_rejected_as_a_shape_problem_not_a_conflict(self):
        self.gw.append(env())
        for i, bad in enumerate((0, -1, 2.0, "2", True, None)):
            with self.subTest(seq=bad):
                got = self.gw.append(env(seq=bad, sid=f"bad-{i}"))
                self.assertEqual(got["status"], "rejected", got)
                self.assertIn("seq must be the ticket's next sequence number, a whole number from 1", got["reason"])
        self.assertEqual(self.n("event_log"), 1)
        self.assertEqual(self.n("rejected"), 6)

    def test_a_missing_seq_is_rejected_on_append_because_the_caller_must_say_what_it_expects(self):
        self.gw.append(env())
        e = env(sid="no-seq")
        del e["seq"]
        got = self.gw.append(e)
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("seq must be", got["reason"])
        self.assertEqual(self.n("event_log"), 1)

    def test_a_stale_seq_from_a_writer_that_is_not_dume_is_rejected_under_ir2_not_a_conflict(self):
        self.gw.append(env())
        gw = self.open(writer="Scheduler")
        got = gw.append(env(seq=5, sid="w"))
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("IR-2", got["reason"])

    def test_a_stale_seq_dated_too_far_ahead_is_rejected_under_ir8_not_a_conflict(self):
        self.gw.append(env())
        got = self.gw.append(env(seq=5, sid="fut", ts=T0 + 601))
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("IR-8", got["reason"])

    def test_a_conflict_leaves_the_connection_free_the_next_append_needs_no_reopen(self):
        self.gw.append(env())
        self.gw.append(env(seq=5, sid="far"))
        self.assertFalse(self.gw.con.in_transaction)
        self.assertEqual(self.gw.append(env(seq=2, sid="ok"))["status"], "accepted")

    def test_a_refused_call_does_not_move_the_ticket_state_row(self):
        self.gw.append(env())
        before = self.gw.state("1712")
        self.gw.append(env(seq=4, sid="far", kind="HOLD_SET", stage=3))
        self.assertEqual(self.gw.state("1712"), before)


if __name__ == "__main__":
    unittest.main()
