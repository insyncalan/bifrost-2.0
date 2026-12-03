import os
import sqlite3
import unittest
from unittest import mock

import test_g11_digest_tick as base
from test_g11_digest_tick import BAD_FACTS, DEADLINE, NOW, FakeLedger, Sender, digest_tick

R1 = {"row": 5, "stage": 1, "stage_numbering": 2}
LEAD = ["--lead", "lead-a", "--have", "10"]
SEND = ["--send", "--deadline", DEADLINE]


class More(unittest.TestCase):
    setUp, files, run_tick, run_rows, short_args, entry_args = (getattr(base.Tick, n) for n in ("setUp", "files", "run_tick", "run_rows", "short_args", "entry_args"))

    def test_a_dry_run_prints_the_entry_lines_bare_or_with_digest_x(self):
        _, blank, _ = self.run_tick(self.entry_args() + ["--deadline", "  "], Sender())
        _, real, _ = self.run_tick(self.entry_args() + ["--deadline", "X"], Sender())
        self.assertEqual(blank.splitlines(), ["ENTRY BLOCKED 5: lint not checked or failed", "ENTRY BLOCKED 5: stamp on exact hash not checked or failed"])
        self.assertEqual(real.splitlines(), [l + " digest X" for l in blank.splitlines()])

    def test_a_bad_stage_or_numbering_exits_2_with_no_entry_line(self):
        for row in (dict(R1, stage=9), dict(R1, stage_numbering="x")):
            code, out, err = self.run_rows({"5": row}, self.files(["5"], {"5": BAD_FACTS}) + LEAD)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(err.startswith("NOT CHECKED: ticket 5"))

    def test_two_blocked_tickets_send_both_entry_lines(self):
        s = Sender()
        self.run_rows({"5": R1, "6": dict(R1, row=6)}, self.files(["5", "6"], {"5": BAD_FACTS, "6": BAD_FACTS}) + LEAD + SEND, s)
        self.assertEqual([c[1][:15] for c in s.calls], ["ENTRY BLOCKED 5", "ENTRY BLOCKED 5", "ENTRY BLOCKED 6", "ENTRY BLOCKED 6"])

    def test_a_stopped_ticket_outside_the_queue_gets_an_entry_line(self):
        _, out, _ = self.run_rows({"5": dict(R1, stopped={"at": 100, "reason": "r", "by": "owner-a"})}, self.files([], {"5": BAD_FACTS}) + LEAD)
        self.assertIn("ENTRY BLOCKED 5: lint not checked or failed", out)

    def test_the_ledger_and_the_outbox_are_closed_after_main(self):
        k, cons, real = FakeLedger({}), [], digest_tick.notifier.open_outbox
        with mock.patch.object(digest_tick.notifier, "open_outbox", side_effect=lambda p: cons.append(real(p)) or cons[-1]):
            self.run_tick(self.short_args() + SEND, Sender(), opener=lambda: k)
        self.assertTrue(k.closed)
        with self.assertRaises(sqlite3.ProgrammingError):
            cons[0].execute("SELECT 1")

    def test_now_none_uses_the_patched_clock(self):
        with mock.patch.object(digest_tick.time, "time", return_value=NOW + 0.7):
            self.run_tick(self.short_args() + SEND, Sender(), now=None)
        con = sqlite3.connect(os.path.join(self.state, "notifier.db"))
        rows = con.execute("SELECT created_ts, idem_key FROM outbox").fetchall()
        con.close()
        self.assertEqual([r[0] for r in rows], [NOW])
        self.assertIn(digest_tick.notifier._day(NOW), rows[0][1])

    def test_a_facts_list_is_not_checked_not_a_crash(self):
        self.assertEqual(self.run_tick(self.files(["5"], []) + LEAD + SEND, Sender()), (2, "", "NOT CHECKED: the facts file must hold a json object (nothing sent)\n"))
