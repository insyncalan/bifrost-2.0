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
        self.assertEqual(r.stderr, "NOT CHECKED: board file not read (OSError)\n")
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        self.assertEqual(j["board"], "not checked: board file not read (OSError)")

    def test_entry_facts_bodies_refuses_a_fifo(self):
        t0 = time.monotonic()
        r, j = self._facts("--bodies")
        self.refused(r, 1, "entry_facts --bodies", t0)
        self.assertEqual(r.stderr, "NOT CHECKED: bodies file not read (OSError)\n")
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        self.assertIn("bodies file not read (OSError)", json.dumps(j))

    def test_entry_facts_stamps_refuses_a_fifo(self):
        t0 = time.monotonic()
        r, j = self._facts("--stamps")
        self.refused(r, 1, "entry_facts --stamps", t0)
        self.assertEqual(r.stderr, "NOT CHECKED: stamps file not read (OSError)\n")
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        self.assertIn("stamps file not read (OSError)", json.dumps(j))

    # the race: the path is a regular file at check time, a FIFO at open time (os.lstat/os.stat patched to say regular): never hangs
    def test_helper_race_regular_then_fifo_refuses(self):
        code = ("import os,sys,stat,time\nsys.path.insert(0, ENG)\nfrom bifrost import regfile\n"
                "real = os.stat(sys.argv[2])\n"
                "fake = os.stat_result((stat.S_IFREG | 0o644,) + tuple(real)[1:])\n"
                "os.lstat = lambda *a, **k: fake\nos.stat = lambda *a, **k: fake\n"
                "t0 = time.monotonic()\n"
                "try:\n    regfile.read_regular_text(sys.argv[1])\nexcept OSError as e:\n    print('%s %s' % (type(e).__name__, e))\n"
                "print(time.monotonic() - t0 < 5)\n").replace("ENG", repr(ENGINE))
        t0 = time.monotonic()
        r = run(["-c", code, self.fifo, self.w("real.txt", "x")])
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(r.stdout, "OSError fifo is not a regular file\nTrue\n", r.stderr)

    def test_helper_symlink_to_fifo_refuses_at_once(self):
        os.symlink(self.fifo, self.p("fl"))
        code = "import sys\nsys.path.insert(0, %r)\nfrom bifrost import regfile\ntry:\n    regfile.read_regular_text(sys.argv[1])\nexcept OSError as e:\n    print(e)\n" % ENGINE
        t0 = time.monotonic()
        r = run(["-c", code, self.p("fl")])
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(r.stdout, "fl is not a regular file\n", r.stderr)

    # the size cap (the exit_tick 8 MB): a sparse file over it is refused at once, never read
    def _big(self):
        p = self.p("big.json")
        with open(p, "wb") as fh:
            fh.truncate(8 * 1024 * 1024 + 1)
        return p

    def test_helper_refuses_a_file_over_the_cap(self):
        with self.assertRaises(ValueError) as c:
            regfile.read_regular_text(self._big())
        self.assertEqual(str(c.exception), "file too big (over 8388608 bytes)")

    def test_entry_check_refuses_a_file_over_the_cap(self):
        t0 = time.monotonic()
        r = run(["bifrost/entry_check.py", self._big()])
        self.refused(r, 2, "entry_check", t0)
        self.assertEqual(r.stderr, "ValueError: file too big (over 8388608 bytes)\n")

    def test_intake_check_refuses_a_file_over_the_cap(self):
        t0 = time.monotonic()
        r = run(["-m", "bifrost.intake_check", "--db", self.db, "--bodies", self._big()])
        self.refused(r, 2, "intake_check", t0)
        self.assertEqual(r.stderr, "not checked: file too big (over 8388608 bytes)\n")

    # the ledger of entry_facts and the --db of intake_check: a bad ledger is one existing reason, rc 1, never a traceback; a symlink or FIFO is refused
    def _ledger(self, path):
        out = self.p("lo")
        t0 = time.monotonic()
        r = run(["-m", "bifrost.entry_facts", "--repo", "r", "--ticket", "1", "--out", out, "--ts", "1", "--ledger", path])
        self.refused(r, 1, "entry_facts --ledger", t0)
        self.assertEqual(r.stdout, "1 read=0 not_checked=18\n")
        with open(os.path.join(out, "1", "facts.json"), encoding="utf-8") as fh:
            return json.load(fh)["ledger"]["state"]

    def test_entry_facts_empty_ledger_is_not_read(self):
        open(self.p("empty.db"), "wb").close()
        self.assertEqual(self._ledger(self.p("empty.db")), "not checked: ledger not read (OperationalError)")

    def test_entry_facts_ledger_without_ticket_state_is_not_read(self):
        con = sqlite3.connect(self.p("nots.db"))
        con.execute("create table event_log(seq integer primary key,kind,result,head,actor,time_dubai,body,evidence,ticket)")
        con.commit()
        con.close()
        self.assertEqual(self._ledger(self.p("nots.db")), "not checked: ledger not read (OperationalError)")

    def test_entry_facts_ledger_fifo_and_symlink_are_not_read(self):
        os.symlink(self.db, self.p("db_link"))
        self.assertEqual(self._ledger(self.fifo), "not checked: ledger not read (OSError)")
        self.assertEqual(self._ledger(self.p("db_link")), "not checked: ledger not read (OSError)")

    def test_intake_check_db_symlink_refused(self):
        os.symlink(self.db, self.p("db_link"))
        t0 = time.monotonic()
        r = run(["-m", "bifrost.intake_check", "--db", self.p("db_link")])
        self.refused(r, 2, "intake_check --db", t0)
        self.assertEqual(r.stderr, "not checked: --db %s is not a file\n" % self.p("db_link"))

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
