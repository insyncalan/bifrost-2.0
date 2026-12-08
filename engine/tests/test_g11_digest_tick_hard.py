"""Row 1933: tools/digest_tick.py hardening: the lock, the stop file, bad input files, and the pinned survivors of the mutation sweep."""
import contextlib
import fcntl
import io
import json
import os
import unittest
from pathlib import Path

import test_g11_digest_tick as base
from test_g11_digest_tick import BAD_FACTS, DEADLINE, NOW, FakeLedger, Sender, digest_tick

R1 = {"row": 5, "stage": 1, "stage_numbering": 2}
LEAD, REAL_LEAD = ["--lead", "lead-a", "--have", "10"], __import__("bifrost.pickup_path", fromlist=["BUILD_LEADS"]).BUILD_LEADS[2]
SEND = ["--send", "--deadline", DEADLINE]
BUSY = "digest-tick busy: another run holds the lock, nothing done"
STOPPED = "digest tick: stop file set, nothing sent"


class AlwaysFails(Sender):
    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        raise RuntimeError("send returned 1")


class Hard(unittest.TestCase):
    setUp, files, run_tick, run_rows, short_args, entry_args = (getattr(base.Tick, n) for n in ("setUp", "files", "run_tick", "run_rows", "short_args", "entry_args"))

    def opened(self):
        self.n = []
        return lambda: self.n.append(1) or FakeLedger({})

    def test_a_held_lock_is_one_line_exit_0_nothing_sent_no_kv(self):
        s = Sender()
        with open(os.path.join(self.state, "digest-tick.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, out, err = self.run_tick(self.short_args() + SEND, s, opener=self.opened())
        self.assertEqual((code, out, err, s.calls, self.n), (0, BUSY + "\n", "", [], []))

    def test_the_lock_is_free_after_a_run(self):
        s = Sender()
        self.run_tick(self.short_args() + SEND, s)
        code, out, _ = self.run_tick(self.short_args() + SEND, Sender(), now=NOW + 60)
        self.assertEqual((code, BUSY in out), (0, False))
        with open(os.path.join(self.state, "digest-tick.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_dry_run_takes_no_lock_and_makes_no_lock_file(self):
        lockpath = os.path.join(self.state, "digest-tick.lock")
        self.assertFalse(os.path.lexists(lockpath))
        code, out, _ = self.run_tick(self.short_args(), Sender())
        self.assertEqual((code, BUSY in out), (0, False))
        self.assertFalse(os.path.lexists(lockpath))

    def test_a_lock_that_is_not_a_file_is_not_checked_exit_2(self):
        os.mkdir(os.path.join(self.state, "digest-tick.lock"))
        s = Sender()
        code, out, err = self.run_tick(self.short_args() + SEND, s)
        self.assertEqual((code, s.calls), (2, []))
        self.assertTrue((out + err).startswith("NOT CHECKED: "))
        self.assertEqual(len((out + err).splitlines()), 1)

    def test_the_stop_file_stops_a_send_exit_0(self):
        open(os.path.join(self.state, "digest-tick.off"), "w").close()
        s = Sender()
        code, out, err = self.run_tick(self.short_args() + SEND, s, opener=self.opened())
        self.assertEqual((code, out, err, s.calls, self.n), (0, STOPPED + "\n", "", [], []))
        self.assertFalse(os.path.exists(os.path.join(self.state, "notifier.db")))

    def test_the_stop_file_does_not_stop_a_dry_run(self):
        open(os.path.join(self.state, "digest-tick.off"), "w").close()
        code, out, _ = self.run_tick(self.short_args(), Sender())
        self.assertEqual((code, out), (0, REAL_LEAD + ": 7 of 10 in Build, short by 3 (the queue is empty)\n"))

    def test_no_stop_file_and_a_send_goes_out(self):
        s = Sender()
        code, out, _ = self.run_tick(self.short_args() + SEND, s)
        self.assertEqual((code, len(s.calls), STOPPED in out), (0, 1, False))

    def test_a_queue_that_is_not_a_list_is_one_not_checked_line_exit_2(self):
        for bad in ({"5": 1}, "5", 5, None):
            s = Sender()
            code, out, err = self.run_tick(self.files(bad, {}) + LEAD + SEND, s)
            self.assertEqual((code, out, s.calls), (2, "", []), bad)
            self.assertTrue(err.startswith("NOT CHECKED: "), bad)
            self.assertEqual(len(err.splitlines()), 1)
            self.assertNotIn("NOT CHECKED: NOT CHECKED", err)
            self.assertFalse(os.path.exists(os.path.join(self.state, "notifier.db")))

    def test_a_facts_file_that_is_not_an_object_is_one_not_checked_line_exit_2(self):
        for bad in ([], [1], "x", 3, None):
            s = Sender()
            code, out, err = self.run_tick(self.files(["5"], bad) + LEAD + SEND, s)
            self.assertEqual((code, out, s.calls), (2, "", []), bad)
            self.assertTrue(err.startswith("NOT CHECKED: "), bad)
            self.assertEqual(len(err.splitlines()), 1)

    def test_a_dry_run_with_a_bad_queue_exits_2_too(self):
        code, out, err = self.run_tick(self.files({}, {}) + LEAD, Sender())
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("NOT CHECKED: "))

    # survivors of the mutation sweep
    def test_a_dry_run_with_a_deadline_prints_digest_dl(self):
        _, out, _ = self.run_tick(self.short_args() + ["--deadline", "DL"], Sender())
        self.assertEqual(out, REAL_LEAD + ": 7 of 10 in Build, short by 3 (the queue is empty) digest DL\n")

    def test_a_dry_run_with_a_not_checked_row_exits_2_and_sends_nothing(self):
        s = Sender()
        code, out, err = self.run_rows({"5": dict(R1, stage=9)}, self.files(["5"], {}) + LEAD, s)
        self.assertEqual((code, s.calls), (2, []))
        self.assertTrue(err.startswith("NOT CHECKED: ticket 5"))

    def test_two_failing_queue_tickets_give_both_sends(self):
        s = AlwaysFails()
        code, out, err = self.run_rows({"5": R1, "6": dict(R1, row=6)}, self.files(["5", "6"], {"5": BAD_FACTS, "6": BAD_FACTS}) + LEAD + SEND, s)
        self.assertEqual(code, 2)
        self.assertEqual([c[1][:15] for c in s.calls if c[1].startswith("ENTRY")], ["ENTRY BLOCKED 5", "ENTRY BLOCKED 5", "ENTRY BLOCKED 6", "ENTRY BLOCKED 6"])
        self.assertEqual(len(err.splitlines()), 4)
        self.assertEqual(len(out.splitlines()), 4)

    def test_send_makes_a_state_dir_that_is_not_there(self):
        sd = os.path.join(self.d, "new", "sub")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = digest_tick.main(["--state-dir", sd] + self.short_args() + SEND, opener=lambda: FakeLedger({}), sender=Sender(), now=NOW)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(os.path.join(sd, "notifier.db")))
        self.assertTrue(os.path.isfile(os.path.join(sd, "digest-tick.lock")))

    def test_a_kv_failure_line_has_exactly_one_not_checked_prefix(self):
        k = FakeLedger({})
        k.failed_lines = lambda: ["read of ticket 9 failed: Boom", "NOT CHECKED: read of ticket 8 failed: Bang"]
        _, _, err = self.run_tick(self.short_args(), Sender(), opener=lambda: k)
        self.assertEqual(err.splitlines(), ["NOT CHECKED: read of ticket 9 failed: Boom", "NOT CHECKED: read of ticket 8 failed: Bang"])

    def fds(self):
        import gc; gc.collect()      # an event loop dropped by an earlier test dies at a random gc run: collect first so the count is steady
        return len(os.listdir("/proc/self/fd"))

    def test_a_queue_only_dry_run_without_facts_runs_exit_0(self):
        q = os.path.join(self.d, "q.json")
        Path(q).write_text("[]")
        code, out, err = self.run_tick(["--queue", q, "--lead", "lead-a", "--have", "7"], Sender())
        self.assertEqual((code, out, err), (0, "lead-a: 7 of 10 in Build, short by 3 (the queue is empty)\n", ""))

    def test_a_lock_that_is_a_directory_prints_the_not_a_regular_file_text_exit_2(self):
        path = os.path.join(self.state, "digest-tick.lock")
        os.mkdir(path)
        s = Sender()
        code, out, err = self.run_tick(self.short_args() + SEND, s)
        self.assertEqual((code, out, err, s.calls), (2, "NOT CHECKED: %s is not a regular file (nothing done)\n" % path, "", []))
        self.assertNotIn("cannot take the lock in", out)

    def test_a_busy_lock_closes_its_descriptor(self):
        with open(os.path.join(self.state, "digest-tick.lock"), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = self.fds()
            self.assertEqual((digest_tick.lock(self.state), digest_tick.lock(self.state)), (None, None))
            self.assertEqual(self.fds(), before)

    def test_a_flock_error_other_than_busy_is_not_checked_exit_2_and_leaks_no_descriptor(self):
        import errno
        from unittest import mock
        before = self.fds()
        s = Sender()
        with mock.patch.object(digest_tick.fcntl, "flock", side_effect=OSError(errno.ENOLCK, "no locks")):
            code, out, err = self.run_tick(self.short_args() + SEND, s)
        self.assertEqual((code, out, err, s.calls), (2, "NOT CHECKED: cannot take the lock in %s: OSError (nothing done)\n" % self.state, "", []))
        self.assertEqual(self.fds(), before)

    def test_a_flock_that_would_block_is_busy_for_eagain_and_ewouldblock(self):
        import errno
        from unittest import mock
        for no in {errno.EAGAIN, errno.EWOULDBLOCK}:
            before = self.fds()
            with mock.patch.object(digest_tick.fcntl, "flock", side_effect=BlockingIOError(no, "again")):
                self.assertIsNone(digest_tick.lock(self.state))
            self.assertEqual(self.fds(), before)

    def test_a_path_swapped_to_a_fifo_after_the_check_is_refused_and_leaks_nothing(self):
        from unittest import mock
        path = os.path.join(self.state, "digest-tick.lock")
        os.mkfifo(path)
        before = self.fds()
        with mock.patch.object(digest_tick.os.path, "lexists", return_value=False):      # the check saw nothing; the swap came after
            with self.assertRaises(NotADirectoryError):
                digest_tick.lock(self.state)
        self.assertEqual(self.fds(), before)

    def test_a_path_swapped_to_a_symlink_after_the_check_is_not_followed(self):
        from unittest import mock
        target = os.path.join(self.d, "victim")
        Path(target).write_text("x")
        os.symlink(target, os.path.join(self.state, "digest-tick.lock"))
        before = self.fds()
        with mock.patch.object(digest_tick.os.path, "lexists", return_value=False):
            with self.assertRaises(OSError):
                digest_tick.lock(self.state)
        self.assertEqual(self.fds(), before)
        self.assertEqual(Path(target).read_text(), "x")


if __name__ == "__main__":
    unittest.main()
