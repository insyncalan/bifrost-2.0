"""FIFO group 2 part F2a: audit_ready (--db) and back_move (the transitions table, env BIFROST_TRANSITIONS) refuse a non-regular input file BEFORE opening it
(open() and sqlite3.connect() on a FIFO with no writer block forever). Each case runs as a SUBPROCESS under a 20 s timeout (a regression = a hang = a failure).
The race tests wrap os.open in the subprocess: on the Nth call for the target path the regular file is renamed away and a FIFO is made at the path, then the real os.open runs.
The sqlite --db has NO size cap; the JSON/text table has the 8 MB cap. Fakes only; no git, no sleep."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
from bifrost import db, ledger  # noqa: E402

CAP = "file too big (over 8388608 bytes)"
RULES = os.path.join(os.path.dirname(ENGINE), "rules", "transitions.json")
RACE = ("import os, sys, json, importlib\nsys.path.insert(0, %r)\nm = importlib.import_module(sys.argv[1])\n"
        "target, nth, args = sys.argv[2], int(sys.argv[3]), json.loads(sys.argv[4])\nreal = os.open\nseen = []\n"
        "def fake(p, *a, **k):\n"
        "    if os.fspath(p) == target:\n"
        "        seen.append(1)\n"
        "        if len(seen) == nth:\n            os.rename(target, target + '.moved')\n            os.mkfifo(target)\n"
        "    return real(p, *a, **k)\n"
        "os.open = fake\nrc = m.main(args)\nprint('OPENS', len(seen), file=sys.stderr)\nsys.exit(rc)\n") % ENGINE


class F2a(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.d = self._td.name
        self.fifo = self.p("fifo")
        os.mkfifo(self.fifo)
        self.ledger = self.p("l.db")
        con = db.migrate(db.connect(self.ledger))
        for i, ev in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):      # ticket 7 at stage 1
            got = ledger.submit(con, {"ticket": "7", "source": "gh", "source_id": "s%d" % i, "event": ev, "actor": "dume", "role": "Dum-E", "ts": i})
            assert got["status"] == "accepted", got
        con.close()
        self.rules = self.p("t.json")
        with open(RULES, "rb") as src, open(self.rules, "wb") as dst:
            dst.write(src.read())

    def p(self, n):
        return os.path.join(self.d, n)

    def run_py(self, args, site, env=None):
        e = dict(os.environ)
        e.pop("BIFROST_TRANSITIONS", None)
        e.update(env or {})
        try:
            return subprocess.run([sys.executable] + args, cwd=ENGINE, capture_output=True, text=True, timeout=20, env=e)
        except subprocess.TimeoutExpired:
            self.fail("HANG (timeout 20 s): " + site)

    def audit(self, db_, site):
        return self.run_py(["-m", "bifrost.audit_ready", "--db", db_], site)

    def back(self, table, site, to="0"):
        return self.run_py(["-m", "bifrost.back_move", "--db", self.ledger, "--ts", "9", "--ticket", "7", "--to", to, "--done-check", "x"], site, {"BIFROST_TRANSITIONS": table})

    def race(self, mod, target, nth, args, site, env=None):
        r = self.run_py(["-c", RACE, "bifrost." + mod, target, str(nth), json.dumps(args)], site, env)
        self.assertTrue(os.path.exists(target + ".moved"), site + ": the swap did not happen")
        os.remove(target)
        os.rename(target + ".moved", target)
        return r

    def one(self, r, rc, line, site):
        self.assertEqual(r.returncode, rc, site + " " + r.stderr)
        self.assertNotIn("Traceback", r.stderr + r.stdout, site)
        self.assertEqual(r.stdout, "", site)
        self.assertEqual("".join(x + "\n" for x in r.stderr.splitlines() if not x.startswith("OPENS ")), line, site)

    # audit_ready --db
    def test_audit_ready_fifo_refused(self):
        self.one(self.audit(self.fifo, "audit fifo"), 2, "not checked: --db %s is not a file\n" % self.fifo, "audit fifo")

    def test_audit_ready_symlinks_refused(self):
        os.symlink(self.fifo, self.p("to_fifo"))
        os.symlink(self.ledger, self.p("to_db"))
        self.one(self.audit(self.p("to_fifo"), "audit link to fifo"), 2, "not checked: --db %s is not a file\n" % self.p("to_fifo"), "audit link to fifo")
        self.one(self.audit(self.p("to_db"), "audit link to db"), 2, "not checked: to_db is not a regular file\n", "audit link to db")

    def test_audit_ready_race_refused(self):
        self.one(self.race("audit_ready", self.ledger, 1, ["--db", self.ledger], "audit race"), 2, "not checked: l.db is not a regular file\n", "audit race")

    def test_audit_ready_valid_unchanged(self):
        r = self.audit(self.ledger, "audit valid")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "0 ready events without a body_hash\n", ""))

    # back_move: the transitions table (load_rules)
    def test_back_move_table_fifo_refused(self):
        self.one(self.back(self.fifo, "back_move fifo"), 2, "not checked: fifo is not a regular file\n", "back_move fifo")

    def test_back_move_table_symlink_to_fifo_refused(self):
        os.symlink(self.fifo, self.p("to_fifo"))
        self.one(self.back(self.p("to_fifo"), "back_move link"), 2, "not checked: to_fifo is not a regular file\n", "back_move link")

    def test_back_move_table_over_cap_refused(self):
        with open(self.p("big.json"), "wb") as fh:
            fh.truncate(8 * 1024 * 1024 + 1)
        self.one(self.back(self.p("big.json"), "back_move cap"), 2, "not checked: " + CAP + "\n", "back_move cap")

    def test_back_move_table_race_refused(self):
        a = ["--db", self.ledger, "--ts", "9", "--ticket", "7", "--to", "0", "--done-check", "x"]
        env = {"BIFROST_TRANSITIONS": self.rules}
        self.one(self.race("back_move", self.rules, 1, a, "back_move race load_rules", env), 2, "not checked: t.json is not a regular file\n", "back_move race load_rules")

    def test_back_move_guard_line_race_refused(self):
        a = ["--db", self.ledger, "--ts", "9", "--ticket", "7", "--to", "3", "--done-check", "x"]
        env = {"BIFROST_TRANSITIONS": self.rules}
        r = self.run_py(["-m", "bifrost.back_move"] + a, "guard baseline", env)
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)      # refused with the guard named: _guard_line read the table a second time
        self.one(self.race("back_move", self.rules, 2, a, "back_move race _guard_line", env), 2, "not checked: t.json is not a regular file\n", "back_move race _guard_line")

    def test_back_move_valid_unchanged(self):
        r = self.back(self.rules, "back_move valid")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertTrue(r.stdout.startswith("7: 1 -["), r.stdout)
        self.assertTrue(r.stdout.endswith("dry run 7: 1 step(s), the copy ends at 0; the db was not touched (add --apply)\n"), r.stdout)
        r = self.back(self.p("absent.json"), "back_move absent")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertTrue(r.stderr.startswith("not checked: [Errno 2] No such file or directory: "), r.stderr)


if __name__ == "__main__":
    unittest.main()
