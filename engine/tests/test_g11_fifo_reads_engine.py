"""FIFO group 1 part E1: entry_check, exit_check, intake_check, entry_facts and the regfile helper refuse a non-regular input file BEFORE opening it
(open() on a FIFO with no writer blocks forever). Each module runs as a subprocess under a 5 s timeout. Fakes only; no git, no sleep."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
from bifrost import regfile  # noqa: E402

EC_OUT = '{"actor": "not checked: the actor not given", "failing": [{"check": "pickup", "why": "not checked: no pickup record"}, {"check": "head", "why": "not checked: the main head is not a full sha"}, {"check": "queue_order", "why": "not checked: the queue was not read"}, {"check": "dependencies", "why": "not checked: the dependencies were not read"}, {"check": "file_clash", "why": "not checked: the ticket\'s files or the tickets in stages 2-4 were not read"}, {"check": "claim", "why": "not checked: the claim was not read"}, {"check": "hash_matches", "why": "not checked: a five-item hash was not read"}, {"check": "lint", "why": "not checked: the ready lint verdict was not read"}, {"check": "review_stamp", "why": "not checked: the REVIEW stamp was not read"}, {"check": "named_tests", "why": "not checked: the ticket\'s named tests were not read"}, {"check": "files_on_main", "why": "not checked: the files the ticket adds were not compared with main"}], "head": "not checked: no head", "pr": "not checked: the PR not given", "reason": "blocked", "result": "fail", "skipped": [], "time": "not checked: the time not given"}\n'
XC_OUT = '{"actor": "not checked: the actor not given", "failing": [{"check": "done_signal", "why": "not checked: the head is not a full sha"}, {"check": "named_tests_in_change", "why": "not checked: the ticket\'s named tests were not read"}, {"check": "tests_first", "why": "not checked: the named tests or the tests changed in the diff were not read"}, {"check": "pre_ci_green", "why": "not checked: no record for this head"}, {"check": "scan_clean", "why": "not checked: no record for this head"}], "head": "not checked: no head", "pr": "not checked: the PR not given", "result": "fail", "time": "not checked: the time not given"}\n'


def run(args, mod=None):
    try:
        return subprocess.run([sys.executable] + args, cwd=ENGINE, capture_output=True, text=True, timeout=5)
    except subprocess.TimeoutExpired:
        raise AssertionError("HANG (timeout 5 s): %s" % " ".join(args))


class Fifo(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.d = self._td.name
        self.fifo = self.p("fifo")
        os.mkfifo(self.fifo)
        self.db = self.p("ok.db")
        con = sqlite3.connect(self.db)
        con.execute("create table event_log(seq integer primary key,kind,result,head,actor,time_dubai,body,evidence,ticket)")
        con.execute("create table ticket_state(ticket,state,stage)")
        con.commit()
        con.close()

    def p(self, n):
        return os.path.join(self.d, n)

    def w(self, n, text):
        with open(self.p(n), "w", encoding="utf-8") as fh:
            fh.write(text)
        return self.p(n)

    def refused(self, r, rc, mod, t0):
        self.assertLess(time.monotonic() - t0, 5, mod)
        self.assertEqual(r.returncode, rc, mod + " " + r.stderr)
        self.assertNotIn("Traceback", r.stderr + r.stdout)
        self.assertEqual(len((r.stdout if mod.startswith("entry_facts") else r.stderr).splitlines()), 1, mod)

    # helper
    def test_helper_regular_ok(self):
        f = self.w("a.txt", "hello")
        regfile.check_regular(f)
        self.assertEqual(regfile.read_regular_text(f), "hello")
        self.assertEqual(regfile.read_regular_text(f, 2), "he")

    def test_helper_refuses_fifo_dir_chardev(self):
        for path in (self.fifo, self.d, "/dev/null"):
            with self.assertRaises(OSError, msg=path):
                regfile.check_regular(path)

    def test_helper_symlinks(self):
        f = self.w("a.txt", "x")
        os.symlink(f, self.p("ok_link"))
        os.symlink(self.fifo, self.p("fifo_link"))
        for n in ("ok_link", "fifo_link"):
            with self.assertRaises(OSError, msg=n):
                regfile.read_regular_text(self.p(n))

    def test_helper_missing_is_oserror(self):
        with self.assertRaises(FileNotFoundError):
            regfile.read_regular_text(self.p("nope"))

    # FIFO refusals (rc = the module's existing could-not-run rc 2; one line)
    def test_entry_check_refuses_a_fifo(self):
        t0 = time.monotonic()
        r = run(["bifrost/entry_check.py", self.fifo])
        self.refused(r, 2, "entry_check", t0)
        self.assertEqual(r.stdout, "")
        self.assertEqual(r.stderr, "OSError: fifo is not a regular file\n")

    def test_exit_check_refuses_a_fifo(self):
        t0 = time.monotonic()
        r = run(["bifrost/exit_check.py", self.fifo])
        self.refused(r, 2, "exit_check", t0)
        self.assertEqual(r.stderr, "OSError: fifo is not a regular file\n")

    def test_intake_check_refuses_a_fifo(self):
        t0 = time.monotonic()
        r = run(["-m", "bifrost.intake_check", "--db", self.db, "--bodies", self.fifo])
        self.refused(r, 2, "intake_check --bodies", t0)
        self.assertEqual(r.stderr, "not checked: fifo is not a regular file\n")

    def test_intake_check_board_json_refuses_a_fifo(self):
        t0 = time.monotonic()
        r = run(["-m", "bifrost.intake_check", "--db", self.db, "--board-json", self.fifo])
        self.refused(r, 2, "intake_check --board-json", t0)
        self.assertEqual(r.stderr, "not checked: fifo is not a regular file\n")

    def _facts(self, opt, fifo=True, text=None):
        f = self.fifo if fifo else self.w("in.json", text)
        out = self.p("o")
        r = run(["-m", "bifrost.entry_facts", "--repo", "r", "--ticket", "1", "--out", out, "--ts", "1", "--ledger", self.db, opt, f])
        with open(os.path.join(out, "1", "facts.json"), encoding="utf-8") as fh:
            return r, json.load(fh)

    def test_entry_facts_refuses_a_fifo(self):
        t0 = time.monotonic()
        r, j = self._facts("--board-json")
        self.refused(r, 1, "entry_facts --board-json", t0)
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        self.assertEqual(j["board"], "not checked: board file not read (OSError)")

    def test_entry_facts_bodies_refuses_a_fifo(self):
        t0 = time.monotonic()
        r, j = self._facts("--bodies")
        self.refused(r, 1, "entry_facts --bodies", t0)
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        self.assertIn("bodies file not read (OSError)", json.dumps(j))

    def test_entry_facts_stamps_refuses_a_fifo(self):
        t0 = time.monotonic()
        r, j = self._facts("--stamps")
        self.refused(r, 1, "entry_facts --stamps", t0)
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        self.assertIn("stamps file not read (OSError)", json.dumps(j))

    # differential: a valid regular input gives what the old code gave
    def test_same_entry_check(self):
        for text, out, err, rc in (("{}", EC_OUT, "", 1), ("[1]", "", "ValueError: the facts file must hold a JSON object\n", 2),
                                   ("{bad", "", "JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)\n", 2)):
            r = run(["bifrost/entry_check.py", self.w("f.json", text)])
            self.assertEqual((r.stdout, r.stderr, r.returncode), (out, err, rc), text)

    def test_same_exit_check(self):
        for text, out, err, rc in (("{}", XC_OUT, "", 1), ("[1]", "", "ValueError: the facts file must hold a JSON object\n", 2),
                                   ("{bad", "", "JSONDecodeError: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)\n", 2)):
            r = run(["bifrost/exit_check.py", self.w("f.json", text)])
            self.assertEqual((r.stdout, r.stderr, r.returncode), (out, err, rc), text)

    def test_same_intake_check(self):
        nb = "not checked: no --board-json file, so (c) the stage is not compared with the board"
        cases = (("--bodies", '{"1":"x"}', "%s\n0 flags, 1 not checked\n" % nb, "", 0),
                 ("--bodies", "[1]", "", "not checked: --bodies is not a JSON object\n", 2),
                 ("--board-json", "{bad", "", "not checked: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)\n", 2))
        for opt, text, out, err, rc in cases:
            r = run(["-m", "bifrost.intake_check", "--db", self.db, opt, self.w("f.json", text)])
            self.assertEqual((r.stdout, r.stderr, r.returncode), (out, err, rc), text)

    def test_same_entry_facts(self):
        for text, board in (("{}", "not checked: the board file has no tickets object"),
                            ('{"tickets":{}}', "not checked: ticket 1 is not in the board file"),
                            ("{bad", "not checked: board file not read (JSONDecodeError)")):
            r, j = self._facts("--board-json", False, text)
            self.assertEqual((r.stdout, r.returncode, j["board"]), ("1 read=0 not_checked=18\n", 1, board), text)


if __name__ == "__main__":
    unittest.main()
