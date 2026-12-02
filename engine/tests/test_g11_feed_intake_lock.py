"""Row 1951: feed_events --kv --apply refuses a <state-file>.lock that is not a regular file (a FIFO, a directory, a dangling symlink, a link to one of those).
Reuses the fakes of test_g11_feed_intake.py (Env). Every in-process run happens in a thread with a timeout and the CLI runs as a subprocess with a timeout, so a FIFO hang fails the test, not the suite."""
import json
import os
import stat
import subprocess
import sys
import threading
import unittest
from unittest import mock

from test_g11_feed_intake import Env, opened, fe

REFUSED = "REFUSED: --state-file lock %s is not a regular file, nothing polled, nothing written"
WAIT = 5
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


class LockPath(Env):
    def setUp(self):
        super().setUp()
        self.polls = []

    def fetch(self, repo, etag, page, per_page=None):
        self.polls.append(repo)
        return self.fetch_of([opened(7, 7)])(repo, etag, page, per_page)

    def go(self, state, fifo=None):
        res = []
        t = threading.Thread(target=lambda: res.append(self.run_main(["--kv", "--apply", "--state-file", state], fetch=self.fetch, send=self.send_ok)), daemon=True)
        t.start()
        t.join(WAIT)
        if t.is_alive():
            if fifo:      # free the blocked opener so the thread ends
                try:
                    os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
                except OSError:
                    pass
                t.join(1)
            self.fail("the run did not return within %s s (hang)" % WAIT)
        return res[0]

    def path(self, name):
        return os.path.join(self.d.name, name)

    def lockof(self, state):
        return state + ".lock"

    def fifo_lock(self, state):
        os.mkfifo(self.lockof(state))
        return self.lockof(state)

    def listing(self):
        return sorted(os.listdir(self.d.name))

    def valid_state(self, state):
        with open(state, "w") as f:
            json.dump({"last_id": 1}, f)

    def test_a_fifo_lock_path_is_refused_and_never_opened(self):
        s = self.state
        lk = self.fifo_lock(s)
        rc, out, err = self.go(s, fifo=lk)
        self.assertEqual((rc, self.polls), (1, []))
        self.assertIn(REFUSED % lk, out)
        # state file missing and state file valid: same refusal
        self.valid_state(s)
        rc, out, err = self.go(s, fifo=lk)
        self.assertEqual((rc, self.polls), (1, []))
        self.assertIn(REFUSED % lk, out)

    def test_a_fifo_lock_path_is_refused_by_the_real_cli_within_8_s(self):
        s = self.state
        lk = self.fifo_lock(s)
        env = {k: v for k, v in os.environ.items()}
        env.update({fe.KILL_ENV: "1", "PYTHONPATH": os.path.join(ROOT, "engine") + os.pathsep + ROOT})
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "feed_events.py"), "--kv", "--apply", "--state-file", s],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, stdin=subprocess.DEVNULL)
        try:
            out, err = p.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill()
            try:      # free a blocked opener, then reap
                os.close(os.open(lk, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                pass
            p.communicate()
            self.fail("the CLI did not return within 8 s (hang)")
        self.assertEqual(p.returncode, 1, (out, err))
        self.assertIn(REFUSED % lk, out)
        self.assertNotIn("Traceback", err)
        self.assertTrue(stat.S_ISFIFO(os.lstat(lk).st_mode))

    def test_a_directory_or_bad_symlink_lock_path_is_refused(self):
        made = []
        # directory
        s1 = self.path("s1.json")
        os.mkdir(self.lockof(s1))
        # dangling symlink
        s2 = self.path("s2.json")
        os.symlink(self.path("nowhere"), self.lockof(s2))
        # symlink to a directory
        s3, d = self.path("s3.json"), self.path("adir")
        os.mkdir(d)
        os.symlink(d, self.lockof(s3))
        # symlink to a FIFO
        s4, f = self.path("s4.json"), self.path("afifo")
        os.mkfifo(f)
        os.symlink(f, self.lockof(s4))
        for s in (s1, s2, s3, s4):
            rc, out, err = self.go(s, fifo=f)
            self.assertEqual((rc, self.polls), (1, []), s)
            self.assertIn(REFUSED % self.lockof(s), out)

    def test_a_lock_refusal_writes_nothing(self):
        s = self.state
        lk = self.fifo_lock(s)
        s2, d = self.path("s2.json"), self.path("adir")
        os.mkdir(d)
        os.symlink(d, self.lockof(s2))
        before = self.listing()
        for st in (s, s2):
            rc, out, err = self.go(st, fifo=lk)
            self.assertEqual(rc, 1, st)
        self.assertEqual(self.listing(), before)
        self.assertTrue(stat.S_ISFIFO(os.lstat(lk).st_mode))
        self.assertEqual((self.store, self.kvl.guard.calls, self.polls, self.ops), ({}, [], [], []))

    def test_a_missing_or_regular_lock_file_still_runs(self):
        s = self.state
        self.valid_state(s)
        self.assertFalse(os.path.lexists(self.lockof(s)))
        rc, out, err = self.go(s)          # lock path missing (first run of the lock)
        self.assertEqual((rc, len(self.polls), sorted(self.store)), (0, 1, ["7"]), out)
        self.assertNotIn("REFUSED", out)
        self.assertTrue(os.path.isfile(self.lockof(s)))
        # the lock file is now a regular file: runs again
        self.polls.clear()
        self.store.clear()
        self.valid_state(s)
        rc, out, err = self.go(s)
        self.assertEqual((rc, len(self.polls), sorted(self.store)), (0, 1, ["7"]), out)
        self.assertNotIn("REFUSED", out)

    def test_unset_switch_with_a_fifo_lock_path_is_dry(self):
        s = self.state
        lk = self.fifo_lock(s)
        env = {k: v for k, v in os.environ.items() if k != fe.KILL_ENV}
        with mock.patch.dict(os.environ, env, clear=True):
            rc, out, err = self.go(s, fifo=lk)
        self.assertEqual((rc, self.polls), (0, []))
        self.assertIn("live switch not set, dry", out)
        self.assertNotIn("not a regular file", out)
        self.assertTrue(stat.S_ISFIFO(os.lstat(lk).st_mode))

    def test_the_lock_refusal_line_is_printed_once(self):
        s = self.state
        d = self.lockof(s)
        os.mkdir(d)
        rc, out, err = self.go(s)
        self.assertEqual([x for x in out.splitlines() if x.strip()], [REFUSED % d])
        self.assertEqual(err, "")
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
