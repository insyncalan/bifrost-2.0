"""The entry-facts gatherer: facts.json per ticket holds only facts it READ; anything unread says 'not checked: <reason>'. Read-only, deterministic, no network."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest

from bifrost import db, entry_facts as ef, ledger, ready
from tests.test_back_move import env

TS = "29-11-2026 18:30"
BODY = "Fix the thing in `engine/bifrost/a.py` and `engine/bifrost/new.py`.\nDepends on: #7\n\n## Five items\nSize S\nSplit none\n"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@x"]


def sh(*a, cwd):
    return subprocess.run(list(a), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class Facts(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.repo = os.path.join(self.d, "origin.git")
        w = os.path.join(self.d, "w")
        sh("git", "init", "-q", "-b", "main", w, cwd=self.d)
        os.makedirs(os.path.join(w, "engine/bifrost"))
        open(os.path.join(w, "engine/bifrost/a.py"), "w").write("x = 1\n")
        sh("git", "add", ".", cwd=w)
        sh(*GIT, "commit", "-qm", "m", cwd=w)
        self.head = sh("git", "rev-parse", "HEAD", cwd=w)
        sh("git", "clone", "-q", "--bare", w, self.repo, cwd=self.d)
        sh("git", "--git-dir", self.repo, "update-ref", "refs/remotes/origin/main", self.head, cwd=self.d)
        self.db = os.path.join(self.d, "l.sqlite")
        con = db.migrate(db.connect(self.db))
        n = 0
        for t, evs in (("1233", [{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": ready.five_items_hash(BODY)}]),
                       ("7", [{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}]),
                       ("9", [{"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}])):
            for e in evs:
                n += 1
                self.assertEqual(ledger.submit(con, env(e, "s%d" % n, n, t))["status"], "accepted")
        con.close()
        self.bodies = os.path.join(self.d, "bodies.json")
        json.dump({"1233": BODY, "7": "no files", "9": "touches `engine/bifrost/a.py`"}, open(self.bodies, "w"))
        self.out = os.path.join(self.d, "out")

    def run_(self, tickets="1233", *extra, db_=None):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = ef.main(["--repo", self.repo, "--ledger", db_ or self.db, "--ticket", tickets, "--out", self.out, "--ts", TS, *extra])
        return rc, err.getvalue()

    def facts(self, t="1233"):
        return json.load(open(os.path.join(self.out, t, "facts.json")))

    def test_ledger_is_opened_read_only_and_bytes_stay(self):
        raw = open(self.db, "rb").read()
        self.run_("1233,7", "--bodies", self.bodies)
        self.assertEqual(open(self.db, "rb").read(), raw)
        self.assertEqual(sorted(os.listdir(self.d)).count("l.sqlite-wal"), 0)

    def test_unknown_ticket_arg_is_exit_2_and_writes_nothing(self):
        for bad in ("12x", "", "1233,,7"):
            rc, _ = self.run_(bad)
            self.assertEqual(rc, 2, bad)
        self.assertFalse(os.path.exists(self.out))

if __name__ == "__main__":
    unittest.main()
