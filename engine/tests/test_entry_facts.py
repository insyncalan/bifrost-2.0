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

    def test_ledger_state_and_events_are_read(self):
        self.run_("1233")
        f = self.facts()
        self.assertEqual(f["ledger"]["state"], "1")
        self.assertEqual([e["kind"] for e in f["ledger"]["last_events"]], ["READY_CHECK_PASSED", "TICKET_CREATED"])
        self.assertEqual(f["ledger"]["body_hash"], ready.five_items_hash(BODY))
        self.assertEqual(f["head"], self.head)
        self.assertEqual(f["ts"], TS)

    def test_ticket_not_in_ledger_is_not_checked(self):
        rc, _ = self.run_("5555")
        f = self.facts("5555")
        self.assertEqual(rc, 1)
        self.assertTrue(f["ledger"]["state"].startswith("not checked: "))
        self.assertTrue(f["five_hash"]["ready"].startswith("not checked: ") if isinstance(f["five_hash"], dict) else f["five_hash"].startswith("not checked: "))

    def test_file_named_by_body_but_missing_on_main_is_not_checked(self):
        self.run_("1233", "--bodies", self.bodies)
        f = self.facts()
        self.assertEqual(f["files"], ["engine/bifrost/a.py", "engine/bifrost/new.py"])
        self.assertEqual(f["files_on_main"]["engine/bifrost/a.py"], hashlib.sha256(b"x = 1\n").hexdigest())
        self.assertTrue(f["files_on_main"]["engine/bifrost/new.py"].startswith("not checked: "))

    def test_no_bodies_file_means_body_facts_not_checked(self):
        self.run_("1233")
        f = self.facts()
        for k in ("files", "files_on_main", "depends_on", "busy"):
            self.assertTrue(f[k].startswith("not checked: "), k)
        self.assertTrue(f["five_hash"]["now"].startswith("not checked: "))

    def test_depends_and_busy_come_from_body_and_ledger(self):
        self.run_("1233", "--bodies", self.bodies)
        f = self.facts()
        self.assertEqual(f["depends_on"], [{"ticket": "7", "merged": False}])
        self.assertEqual(f["busy"], [{"ticket": "7", "stage": 2, "files": []}, {"ticket": "9", "stage": 2, "files": ["engine/bifrost/a.py"]}])
        self.assertEqual(f["five_hash"]["now"], f["five_hash"]["ready"])

    def test_busy_ticket_without_a_body_makes_busy_not_checked(self):
        json.dump({"1233": BODY}, open(self.bodies, "w"))
        self.run_("1233", "--bodies", self.bodies)
        self.assertTrue(self.facts()["busy"].startswith("not checked: "))

    def test_no_board_file_board_fields_are_not_checked(self):
        self.run_("1233")
        f = self.facts()
        for k in ("board", "queue_top", "claim"):
            self.assertTrue(f[k].startswith("not checked: "), k)

    def test_board_file_is_copied_exact(self):
        bj = os.path.join(self.d, "board.json")
        entry = {"state": "Ready for Build", "claim": {"owners": ["owner-a"]}, "extra": [1, {"a": None}]}
        json.dump({"queue_top": "1233", "tickets": {"1233": entry}}, open(bj, "w"))
        self.run_("1233", "--board-json", bj)
        f = self.facts()
        self.assertEqual((f["board"], f["queue_top"], f["claim"]), (entry, "1233", {"owners": ["owner-a"]}))

    def test_board_file_without_the_ticket_is_not_checked(self):
        bj = os.path.join(self.d, "board.json")
        json.dump({"queue_top": "1", "tickets": {}}, open(bj, "w"))
        self.run_("1233", "--board-json", bj)
        self.assertTrue(self.facts()["board"].startswith("not checked: "))

    def test_ledger_is_opened_read_only_and_bytes_stay(self):
        raw = open(self.db, "rb").read()
        self.run_("1233,7", "--bodies", self.bodies)
        self.assertEqual(open(self.db, "rb").read(), raw)
        self.assertEqual(sorted(os.listdir(self.d)).count("l.sqlite-wal"), 0)

    def test_output_is_deterministic_and_idempotent(self):
        self.run_("1233,9", "--bodies", self.bodies)
        a = open(os.path.join(self.out, "1233", "facts.json"), "rb").read()
        self.run_("9,1233", "--bodies", self.bodies)
        self.assertEqual(a, open(os.path.join(self.out, "1233", "facts.json"), "rb").read())
        self.assertEqual(a, json.dumps(json.loads(a), sort_keys=True, indent=1).encode() + b"\n")

    def test_all_read_exits_0_some_not_checked_exits_1(self):
        bj = os.path.join(self.d, "board.json")
        json.dump({"queue_top": "1233", "tickets": {"1233": {"claim": {"owners": ["owner-a"]}}}}, open(bj, "w"))
        self.assertEqual(self.run_("1233", "--bodies", self.bodies, "--board-json", bj)[0], 1)    # no READY pickup row in the ledger: pickup is not checked
        self.assertEqual(self.run_("1233")[0], 1)

    def test_unknown_ticket_arg_is_exit_2_and_writes_nothing(self):
        for bad in ("12x", "", "1233,,7"):
            rc, _ = self.run_(bad)
            self.assertEqual(rc, 2, bad)
        self.assertFalse(os.path.exists(self.out))

    def test_missing_ledger_file_is_not_checked_not_created(self):
        gone = os.path.join(self.d, "none.sqlite")
        rc, _ = self.run_("1233", db_=gone)
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(gone))
        self.assertTrue(self.facts()["ledger"]["state"].startswith("not checked: "))

    def test_git_error_is_not_checked_not_empty(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = ef.main(["--repo", os.path.join(self.d, "nope"), "--ledger", self.db, "--ticket", "1233", "--out", self.out, "--ts", TS, "--bodies", self.bodies])
        f = self.facts()
        self.assertEqual(rc, 1)
        self.assertTrue(f["head"].startswith("not checked: "))
        self.assertTrue(all(v.startswith("not checked: ") for v in f["files_on_main"].values()))

    def test_not_checked_summary_counts_match(self):
        self.run_("1233")
        f = self.facts()
        nc = [k for k, v in f.items() if isinstance(v, str) and v.startswith("not checked: ")]
        self.assertEqual(sorted(f["summary"]["not_checked_top"]), sorted(nc))


if __name__ == "__main__":
    unittest.main()
