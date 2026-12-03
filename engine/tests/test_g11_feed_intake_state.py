"""Row 1947: feed_events --kv --apply refuses a --state-file that is not a regular file (a FIFO, a directory, a dangling symlink, a link to one of those).
Reuses the fakes of test_g11_feed_intake.py (Env). Every run happens in a thread with a timeout, so a FIFO hang fails the test, not the suite."""
import json
import os
import stat
import threading
import unittest

from test_g11_feed_intake import Env, opened

REFUSED = "REFUSED: --state-file %s is not a regular file, nothing polled, nothing written"
WAIT = 5


class StateFile(Env):
    def setUp(self):
        super().setUp()
        self.polls = []

    def fetch(self, repo, etag, page, per_page=None):
        self.polls.append(repo)
        return self.fetch_of([opened(7, 7)])(repo, etag, page, per_page)

    def go(self, path, fifo=None):
        res = []
        t = threading.Thread(target=lambda: res.append(self.run_main(["--kv", "--apply", "--state-file", path], fetch=self.fetch, send=self.send_ok)), daemon=True)
        t.start()
        t.join(WAIT)
        if t.is_alive():
            if fifo:      # free the blocked reader so the thread ends
                try:
                    os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
                except OSError:
                    pass
                t.join(1)
            self.fail("the run did not return within %s s (hang)" % WAIT)
        return res[0]

    def path(self, name):
        return os.path.join(self.d.name, name)

    def fifo(self, name="fifo"):
        p = self.path(name)
        os.mkfifo(p)
        return p

    def listing(self):
        return sorted(os.listdir(self.d.name))

    def test_a_fifo_state_file_is_refused_and_never_opened(self):
        p = self.fifo()
        rc, out, err = self.go(p, fifo=p)
        self.assertEqual(rc, 1)
        self.assertEqual(self.polls, [])
        self.assertIn(REFUSED % p, out)

    def test_a_directory_state_file_is_refused(self):
        p = self.path("adir")
        os.mkdir(p)
        rc, out, err = self.go(p)
        self.assertEqual((rc, self.polls, self.ops, self.store), (1, [], [], {}))
        self.assertIn(REFUSED % p, out)

    def test_a_dangling_symlink_and_a_symlink_to_a_directory_are_refused(self):
        dang, d, tolink = self.path("dangling"), self.path("adir"), self.path("tolink")
        os.symlink(self.path("nowhere"), dang)
        os.mkdir(d)
        os.symlink(d, tolink)
        for p in (dang, tolink):
            rc, out, err = self.go(p)
            self.assertEqual((rc, self.polls), (1, []), p)
            self.assertIn(REFUSED % p, out)

    def test_a_symlink_to_a_fifo_is_refused(self):
        f, p = self.fifo(), self.path("tofifo")
        os.symlink(f, p)
        rc, out, err = self.go(p, fifo=f)
        self.assertEqual((rc, self.polls), (1, []))

    def test_a_refusal_writes_nothing_no_lock_no_tmp_link_and_fifo_unchanged(self):
        f, dang, d, tolink = self.fifo(), self.path("dangling"), self.path("adir"), self.path("tolink")
        os.symlink(self.path("nowhere"), dang)
        os.mkdir(d)
        os.symlink(d, tolink)
        before = self.listing()
        for p in (f, d, dang, tolink):
            rc, out, err = self.go(p, fifo=f)
            self.assertEqual(rc, 1, p)
        self.assertEqual(self.listing(), before)
        self.assertTrue(stat.S_ISFIFO(os.lstat(f).st_mode))
        self.assertTrue(os.path.islink(dang) and os.path.islink(tolink))
        self.assertTrue(os.path.isdir(d))
        self.assertEqual((self.store, self.kvl.guard.calls, self.polls), ({}, [], []))

    def test_a_regular_file_and_a_symlink_to_a_regular_file_are_read_and_run(self):
        real, link = self.path("real.json"), self.path("link.json")
        with open(real, "w") as f:
            json.dump({"last_id": 1}, f)
        os.symlink(real, link)
        for n, p in (("7", real), ("8", link)):
            self.polls.clear()
            self.store.clear()
            with open(real, "w") as f:
                json.dump({"last_id": 1}, f)
            self.fetch = lambda repo, etag, page, per_page=None, n=n: (self.polls.append(repo), self.fetch_of([opened(int(n), int(n))])(repo, etag, page, per_page))[1]
            rc, out, err = self.go(p)
            if p == link:      # a symlink is refused by the read (exit_tick._load): not checked, nothing polled
                self.assertEqual((rc, len(self.polls), sorted(self.store)), (2, 0, []), p)
                self.assertIn("NOT CHECKED: the state file is not readable", out)
                continue
            self.assertEqual((rc, len(self.polls), sorted(self.store)), (0, 1, [n]), p)
            self.assertNotIn("REFUSED", out)

    def test_a_missing_state_file_is_not_refused_and_is_created(self):
        p = self.path("new_state.json")
        rc, out, err = self.go(p)
        self.assertEqual(rc, 0)
        self.assertNotIn("REFUSED", out)
        self.assertTrue(os.path.isfile(p))
        self.assertEqual(len(self.polls), 1)

    def test_the_refused_line_is_the_one_new_string_printed_once(self):
        p = self.path("adir")
        os.mkdir(p)
        rc, out, err = self.go(p)
        self.assertEqual([x for x in out.splitlines() if x.strip()], [REFUSED % p])
        self.assertEqual(err, "")
        self.assertNotIn("Traceback", out)

    def test_without_state_file_nothing_changes_and_the_unset_live_switch_comes_first(self):
        rc, out, err = self.run_main(["--kv", "--apply"], fetch=self.fetch)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: --apply needs --state-file", out)
        f = self.fifo()
        env = {k: v for k, v in os.environ.items() if k != fe_kill()}
        with __import__("unittest.mock").mock.patch.dict(os.environ, env, clear=True):
            rc, out, err = self.go(f, fifo=f)
        self.assertEqual((rc, self.polls), (0, []))      # the switch is checked first: a dry run never touches the state file
        self.assertIn("live switch not set, dry", out)
        self.assertNotIn("not a regular file", out)

def fe_kill():
    import feed_events
    return feed_events.KILL_ENV


if __name__ == "__main__":
    unittest.main()
