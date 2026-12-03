"""G11 V1 row NEW-N11b (read changes): --send-outbox refuses a blank path and ':memory:' (exit 2, nothing sent, no file opened); a dangling symlink named sweep-tick.off still holds the kill switch for the send."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_g11_v1_sweep_flag_sender import Base, SUMMARY  # noqa: E402
from bifrost import notifier  # noqa: E402


class OutboxPath(Base):
    def _refused(self, path):
        with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")), mock.patch.object(notifier, "notify", side_effect=AssertionError("notify")):
            self.lines.clear()
            self.kv = None
            from test_g11_v1_sweep_flag_sender import ROWS5, EV5, Stub, read, red, NOW
            import sweep_tick
            kv = Stub(ROWS5)
            rc = sweep_tick.main(["--state-dir", self.sd, "--send-outbox", path, "--requester", "req1"], opener=lambda by: kv, out=self.lines.append, gather=read, verify=red, events=EV5, now=NOW, env={})
        self.assertEqual(rc, 2, path)
        self.assertEqual(len([ln for ln in self.lines if ln.startswith("NOT CHECKED: --send-outbox ")]), 1, self.lines)
        self.assertEqual(self.fake.calls, [])
        return self.lines

    def test_an_empty_path_is_not_checked_nothing_sent_nothing_opened(self):
        cwd = tempfile.TemporaryDirectory()
        self.addCleanup(cwd.cleanup)
        old = os.getcwd()
        os.chdir(cwd.name)
        self.addCleanup(os.chdir, old)
        self._refused("")
        self.assertEqual(os.listdir(cwd.name), [])

    def test_a_whitespace_only_path_is_not_checked(self):
        for p in (" ", "   ", "\t", "\n"):
            self._refused(p)

    def test_memory_is_not_checked_and_no_private_db_is_used(self):
        for p in (":memory:", " :memory: "):
            self._refused(p)

    def test_a_file_uri_path_is_not_checked_and_never_sent_live(self):
        for p in ("file::memory:", "FILE::MEMORY:", "file::memory:?cache=shared", "  File:x.db"):
            self._refused(p)

    def test_the_outbox_probe_opens_with_uri_false(self):
        import sqlite3
        import sweep_tick
        real = sqlite3.connect
        seen = []

        def spy(*a, **k):
            seen.append(k.get("uri"))
            return real(*a, **k)
        with mock.patch.object(sweep_tick.sqlite3, "connect", side_effect=spy):
            con, why = sweep_tick.open_outbox_safe(self.box)
        self.assertIsNone(why)
        con.close()
        self.assertEqual(seen, [False, False])      # the probe and notifier.open_outbox (via db.connect)

    def test_a_dangling_symlink_as_the_kill_switch_holds_the_send(self):
        os.symlink(os.path.join(self.sd, "nowhere"), os.path.join(self.sd, "sweep-tick.off"))
        self.assertFalse(os.path.exists(os.path.join(self.sd, "sweep-tick.off")))
        with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")), mock.patch.object(notifier, "notify", side_effect=AssertionError("notify")):
            rc = self.live()
        self.assertEqual(rc, 0)
        self.assertIn("sweep tick: kill switch set, flags not sent", self.lines)
        self.assertEqual(self.fake.calls, [])
        self.assertFalse(os.path.exists(self.box))

    def test_a_normal_new_file_in_an_existing_folder_still_sends(self):
        self.assertEqual(self.live(), 0)
        self.assertEqual(len(self.fake.calls), 2)


if __name__ == "__main__":
    unittest.main()
