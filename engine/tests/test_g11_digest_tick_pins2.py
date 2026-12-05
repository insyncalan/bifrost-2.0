"""Row 1933: tools/digest_tick.py, pins for the survivors of the second hostile read: lock mode and kind, FIFO lock, the OSError text, the observed clock, the live KV name, no-queue and odd-facts runs, the NOT CHECKED status text and the order of the printed lines."""
import contextlib
import io
import os
import sqlite3
import time
import unittest
from unittest import mock

import fcntl
import test_g11_digest_tick as base
from test_g11_digest_tick import BAD_FACTS, DEADLINE, NOW, FakeLedger, Sender, digest_tick
import test_g11_digest_tick_hard as hard

BUSY, LEAD, SEND, AlwaysFails = hard.BUSY, hard.LEAD, hard.SEND, hard.AlwaysFails


class Pins2(unittest.TestCase):
    setUp, files, run_tick, run_rows, short_args, entry_args = (getattr(base.Tick, n) for n in ("setUp", "files", "run_tick", "run_rows", "short_args", "entry_args"))
    lockpath = property(lambda self: os.path.join(self.state, "digest-tick.lock"))

    def test_a_shared_lock_held_by_another_run_is_busy_exit_0(self):
        with open(self.lockpath, "a") as f:
            fcntl.flock(f, fcntl.LOCK_SH)
            s = Sender()
            code, out, err = self.run_tick(self.short_args() + SEND, s)
        self.assertEqual((code, out, err, s.calls), (0, BUSY + "\n", "", []))

    def test_a_lock_that_cannot_be_opened_names_the_dir_and_the_error_class_exit_2(self):
        real_open = os.open

        def deny_lock(path, *a, **k):      # only the lock file is refused: the queue/facts opens (open_regular) must still work
            if str(path).endswith("digest-tick.lock"):
                raise PermissionError(13, "denied")
            return real_open(path, *a, **k)
        with mock.patch.object(digest_tick.os, "open", side_effect=deny_lock):
            code, out, err = self.run_tick(self.short_args() + SEND, Sender())
        self.assertEqual((code, out, err), (2, "NOT CHECKED: cannot take the lock in %s: PermissionError (nothing done)\n" % self.state, ""))

    def test_a_fifo_at_the_lock_path_is_not_checked_and_does_not_block(self):
        os.mkfifo(self.lockpath)
        s = Sender()
        code, out, err = self.run_tick(self.short_args() + SEND, s)    # a blocked open would hang here (the runner uses timeout 5)
        self.assertEqual((code, s.calls, out), (2, [], "NOT CHECKED: %s is not a regular file (nothing done)\n" % self.lockpath))

    def test_the_lock_file_is_made_with_mode_0o644(self):
        old = os.umask(0)
        try:
            os.close(digest_tick.lock(self.state))
        finally:
            os.umask(old)
        self.assertEqual(os.stat(self.lockpath).st_mode & 0o777, 0o644)

    def test_the_explicit_now_is_the_time_of_the_send_not_the_clock(self):
        with mock.patch.object(digest_tick.time, "time", return_value=NOW + 99999):
            code, _, _ = self.run_tick(self.short_args() + SEND, Sender(), now=NOW)
        self.assertEqual(code, 0)
        con = sqlite3.connect(os.path.join(self.state, "notifier.db"))
        try:
            self.assertEqual([r[0] for r in con.execute("SELECT created_ts FROM outbox")], [NOW])
        finally:
            con.close()

    def test_no_now_reads_the_clock(self):
        with mock.patch.object(digest_tick.time, "time", return_value=NOW + 5):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = digest_tick.main(["--state-dir", self.state] + self.short_args() + SEND, opener=lambda: FakeLedger({}), sender=Sender())
        self.assertEqual(code, 0)
        con = sqlite3.connect(os.path.join(self.state, "notifier.db"))
        try:
            self.assertEqual([r[0] for r in con.execute("SELECT created_ts FROM outbox")], [NOW + 5])
        finally:
            con.close()

    def test_the_live_kv_is_opened_under_the_name_digest_tick(self):
        k = FakeLedger({})
        with mock.patch.object(digest_tick.kv_ledger, "open_live", return_value=k) as op:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = digest_tick.main(["--lead", "lead-a", "--have", "7", "--state-dir", self.state])
        op.assert_called_once_with("digest-tick")
        self.assertEqual((code, k.closed), (0, True))

    def test_a_run_with_no_files_gives_the_lead_line_exit_0(self):
        code, out, err = self.run_tick(["--lead", "lead-a", "--have", "7"], Sender())
        self.assertEqual((code, out, err), (0, "lead-a: 7 of 10 in Build, short by 3 (the queue is empty)\n", ""))

    def test_a_facts_only_run_gives_the_lead_line_exit_0(self):
        f = self.files([], {})[2:]
        code, out, err = self.run_tick(f + ["--lead", "lead-a", "--have", "7"], Sender())
        self.assertEqual((code, out, err), (0, "lead-a: 7 of 10 in Build, short by 3 (the queue is empty)\n", ""))

    def test_facts_that_are_not_an_object_for_a_ready_ticket_give_no_entry_line_and_no_crash(self):
        for bad in ("x", ["x"], 5, "", [], 0):
            code, out, err = self.run_tick(self.files(["5"], {"5": bad}) + LEAD, Sender())
            self.assertEqual((code, out, err), (0, "", ""), bad)

    def test_the_not_checked_text_carries_the_status_of_the_send(self):
        for status in ("pending", "escalated"):
            with mock.patch.object(digest_tick.digest_send, "send_digest", return_value={"messages": ["M1"], "sent": [{"line": "L1", "status": status}]}):
                code, out, err = self.run_tick(self.short_args() + SEND, Sender())
            self.assertEqual((code, out, err), (2, "M1\n", "NOT CHECKED: send of 'L1' %s\n" % status), status)

    def test_a_failed_send_has_a_status_word_in_its_line(self):
        code, out, err = self.run_tick(self.short_args() + SEND, AlwaysFails())
        self.assertEqual(code, 2)
        line = err.splitlines()[0]
        self.assertTrue(line.startswith("NOT CHECKED: send of '" + hard.REAL_LEAD + ": 7 of 10 in Build, short by 3"), line)
        self.assertRegex(line, r"' [a-z_]+$")

    def test_the_entry_lines_are_printed_and_sent_before_the_plan_line(self):
        s = Sender()
        code, out, _ = self.run_tick(self.files(["5"], {"5": BAD_FACTS}) + ["--lead", "lead-a", "--have", "7"] + SEND, s)
        self.assertEqual(code, 0)
        kinds = [l.startswith("ENTRY BLOCKED") for l in out.splitlines()]
        self.assertEqual(kinds, [True, True, False])
        self.assertEqual([c[1].startswith("ENTRY BLOCKED") for c in s.calls], [True, True, False])
        self.assertTrue(out.splitlines()[-1].startswith("lead-a: "))


if __name__ == "__main__":
    unittest.main()
