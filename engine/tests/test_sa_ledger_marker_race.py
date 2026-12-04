"""Row 2041 (BIF-07) finding 4: the marker file is swapped for a pipe or a link AFTER the lstat checks. The guard must re-check on the opened file and never hang."""
import os
import shutil
import signal
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_sa_ledger_authority import load_guard  # noqa: E402

MARKER = "APPROVE-DONECHECK aaaaaaaa by Romanoff\n"
CK = {"runs": [["Tests passed", "success"], ["Scan", "success"]]}


class MarkerRace(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.g, c.dir = load_guard(True)

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.dir, True)

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.g.DONECHECK_DIR = self.d
        self.f = os.path.join(self.d, "77.md")
        self.plain = os.path.join(self.d, "plain.md")
        open(self.plain, "w").write(MARKER)
        os.chmod(self.plain, 0o644)
        self.real_lstat = os.lstat

    def run_bounded(self):
        """lstat says 'plain file' for the marker path (the race window); the call must return, not hang"""
        def fake(p, *a, **k):
            return self.real_lstat(self.plain if p == self.f else p, *a, **k)

        def boom(*a):
            raise AssertionError("hang: the guard blocked on the swapped file")
        old = signal.signal(signal.SIGALRM, boom)
        signal.alarm(5)
        try:
            with mock.patch.object(self.g.os, "lstat", side_effect=fake):
                return self.g.donecheck_approve("77", "a" * 40, CK, 5)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

    def test_a_pipe_swapped_in_after_lstat_is_refused_with_no_hang(self):
        os.mkfifo(self.f)
        ok, why = self.run_bounded()
        self.assertFalse(ok)
        self.assertIn("not a trusted marker file", why)

    def test_a_link_swapped_in_after_lstat_is_refused(self):
        os.symlink(self.plain, self.f)
        ok, why = self.run_bounded()
        self.assertFalse(ok)
        self.assertIn("not a trusted marker file", why)

    def test_a_plain_marker_still_counts(self):
        shutil.copy(self.plain, self.f)
        os.chmod(self.f, 0o644)
        ok, why = self.g.donecheck_approve("77", "a" * 40, CK, 5)
        self.assertTrue(ok, why)


class OmittedWriter(unittest.TestCase):
    def test_an_omitted_writer_is_the_trusted_default_writer(self):
        from bifrost import db, ledger
        self.assertEqual(ledger.DEFAULT_WRITER, "Dum-E")
        con = db.migrate(db.connect())
        qa = {"type": "QA_CHECK_RESULT", "check": "ci", "head": "a" * 40, "result": "pass", "run_id": "7", "finished_at": 1700000100}
        for i, e in enumerate([{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, qa], 1):
            env = {"ticket": "W1", "source": "gh", "source_id": "w%d" % i, "event": e, "actor": "x", "role": "Dum-E", "ts": i}
            self.assertEqual(ledger.submit(con, env)["status"], "accepted")      # no writer= at all: QA_CHECK_RESULT (Dum-E only) goes in


if __name__ == "__main__":
    unittest.main()
