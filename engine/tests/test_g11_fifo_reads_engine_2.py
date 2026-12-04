"""FIFO group 1 part E2: seed_stage, cutover, rederive and back_move refuse a non-regular input file BEFORE opening it
(open() on a FIFO with no writer blocks forever). Each case runs as a SUBPROCESS under a 20 s timeout (a regression = a hang = a failure).
The race tests wrap os.open in the subprocess so that on its first call for the target path the regular file is renamed away and a FIFO is made at the path.
Fakes only; no git, no sleep."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
from bifrost import db  # noqa: E402

CAP = "file too big (over 8388608 bytes)"
RACE = ("import os, sys, json, importlib\nsys.path.insert(0, %r)\nm = importlib.import_module(sys.argv[1])\n"
        "target, args = sys.argv[2], json.loads(sys.argv[3])\nreal_lstat, real_open = os.lstat, os.open\ndone = []\n"
        "def swap():\n    if not done:\n        done.append(1)\n        os.rename(target, target + '.moved')\n        os.mkfifo(target)\n"
        "def lstat(p, *a, **k):\n    r = real_lstat(p, *a, **k)\n    if os.fspath(p) == target:\n        swap()\n    return r\n"
        "def op(p, *a, **k):\n    if os.fspath(p) == target:\n        swap()\n    return real_open(p, *a, **k)\n"
        "os.lstat, os.open = lstat, op\nrc = m.main(args)\nprint('SWAPPED', bool(done), file=sys.stderr)\nsys.exit(rc)\n") % ENGINE


class Fifo(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.d = self._td.name
        self.fifo = self.p("fifo")
        os.mkfifo(self.fifo)
        self.ledger = self.p("l.db")
        db.migrate(db.connect(self.ledger)).close()
        self.w("items.json", "[]")
        self.w("bodies.json", "{}")
        self.w("rows.json", '[{"ticket": "1"}]')

    def p(self, n):
        return os.path.join(self.d, n)

    def w(self, n, text):
        with open(self.p(n), "w", encoding="utf-8") as fh:
            fh.write(text)
        return self.p(n)

    def big(self):
        with open(self.p("big.json"), "wb") as fh:
            fh.truncate(8 * 1024 * 1024 + 1)
        return self.p("big.json")

    def run_py(self, args, site):
        try:
            return subprocess.run([sys.executable] + args, cwd=ENGINE, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            self.fail("HANG (timeout 20 s): " + site)

    def tool(self, mod, args, site):
        return self.run_py(["-m", "bifrost." + mod] + args, site)

    def race(self, mod, target, args, site):
        r = self.run_py(["-c", RACE, "bifrost." + mod, target, json.dumps(args)], site)
        self.assertTrue(os.path.exists(target + ".moved"), site + ": the swap did not happen")
        os.remove(target)      # put the regular file back for the next race of the same test
        os.rename(target + ".moved", target)
        return r

    def one(self, r, rc, where, line, site):
        out = r.stdout if where == "out" else r.stderr
        other = r.stderr if where == "out" else r.stdout
        self.assertEqual(r.returncode, rc, site + " " + r.stderr)
        self.assertNotIn("Traceback", r.stderr + r.stdout, site)
        self.assertEqual(out.replace("SWAPPED True\n", "") if where == "err" else out, line, site)
        self.assertEqual(other.replace("SWAPPED True\n", ""), "", site)

    # argument builders
    def seed(self, items=None, db_=None):
        return ["--db", db_ or self.ledger, "--items", items or self.p("items.json"), "--ts", "1"]

    def cut(self, rows=None, db_=None):
        return [rows or self.p("rows.json"), "--ts", "1", "--db", db_ or self.ledger]

    def red(self, bodies=None, db_=None):
        return ["--db", db_ or self.ledger, "--ts", "1", "--ticket", "1", "--bodies", bodies or self.p("bodies.json")]

    def back(self, bodies=None, db_=None):
        return ["--db", db_ or self.ledger, "--ts", "1", "--ticket", "1", "--to", "0", "--bodies", bodies or self.p("bodies.json")]

    # AP13 seed_stage: one JSON line on stdout, rc 2 (its existing "input: <type>: <text>" reason)
    def seed_line(self, text):
        return json.dumps({"applied": False, "problems": ["input: " + text]}) + "\n"

    def test_seed_stage_refuses_a_fifo(self):
        for opt in ("--items", "--prs", "--bodies", "--lint"):
            a = self.seed() + [opt, self.fifo] if opt != "--items" else self.seed(items=self.fifo)
            self.one(self.tool("seed_stage", a, "seed_stage " + opt), 2, "out", self.seed_line("OSError: fifo is not a regular file"), "seed_stage " + opt)

    def test_seed_stage_db_fifo_and_symlink_refused(self):
        os.symlink(self.ledger, self.p("l_link"))
        for n in ("fifo", "l_link"):
            self.one(self.tool("seed_stage", self.seed(db_=self.p(n)), "seed_stage --db " + n), 2, "out", self.seed_line("OSError: %s is not a regular file" % n), "seed_stage --db " + n)

    def test_seed_stage_race_refused(self):
        self.one(self.race("seed_stage", self.p("items.json"), self.seed(), "race items"), 2, "out", self.seed_line("OSError: items.json is not a regular file"), "race items")
        self.one(self.race("seed_stage", self.ledger, self.seed(), "race db"), 2, "out", self.seed_line("OSError: l.db is not a regular file"), "race db")

    def test_seed_stage_cap(self):
        self.one(self.tool("seed_stage", self.seed(items=self.big()), "cap"), 2, "out", self.seed_line("ValueError: " + CAP), "seed_stage cap")

    # AP14 cutover: one JSON line on stdout, rc 2 ("rows file: <type>" / "ledger: <text>")
    def cut_line(self, text):
        return json.dumps({"applied": False, "problems": [text]}) + "\n"

    def test_cutover_refuses_a_fifo(self):
        self.one(self.tool("cutover", self.cut(rows=self.fifo), "cutover rows"), 2, "out", self.cut_line("rows file: OSError"), "cutover rows")
        self.one(self.tool("cutover", self.cut(db_=self.fifo), "cutover db"), 2, "out", self.cut_line("ledger: fifo is not a regular file"), "cutover db")

    def test_cutover_db_symlink_refused(self):
        os.symlink(self.ledger, self.p("l_link"))
        self.one(self.tool("cutover", self.cut(db_=self.p("l_link")), "cutover link"), 2, "out", self.cut_line("ledger: l_link is not a regular file"), "cutover link")

    def test_cutover_race_refused(self):
        self.one(self.race("cutover", self.p("rows.json"), self.cut(), "race rows"), 2, "out", self.cut_line("rows file: OSError"), "race rows")
        self.one(self.race("cutover", self.ledger, self.cut(), "race db"), 2, "out", self.cut_line("ledger: l.db is not a regular file"), "race db")

    def test_cutover_cap(self):
        self.one(self.tool("cutover", self.cut(rows=self.big()), "cap"), 2, "out", self.cut_line("rows file: ValueError"), "cutover cap")

    # AP15 rederive and AP16 back_move: ONE line on stderr, rc 2 (their existing "not checked: <text>" wording)
    def test_rederive_refuses_a_fifo(self):
        self.one(self.tool("rederive", self.red(bodies=self.fifo), "rederive bodies"), 2, "err", "not checked: fifo is not a regular file\n", "rederive bodies")

    def test_rederive_db_fifo_and_symlink_refused(self):
        os.symlink(self.ledger, self.p("l_link"))
        self.one(self.tool("rederive", self.red(db_=self.p("l_link")), "rederive link"), 2, "err", "not checked: l_link is not a regular file\n", "rederive link")
        r = self.tool("rederive", self.red(db_=self.fifo), "rederive fifo db")
        self.one(r, 2, "err", "not checked: needs an existing --db, --ts whole seconds above 0, a ticket and --bodies\n", "rederive fifo db")

    def test_rederive_race_refused(self):
        self.one(self.race("rederive", self.p("bodies.json"), self.red(), "race bodies"), 2, "err", "not checked: bodies.json is not a regular file\n", "race bodies")
        self.one(self.race("rederive", self.ledger, self.red(), "race db"), 2, "err", "not checked: l.db is not a regular file\n", "race db")

    def test_rederive_cap(self):
        self.one(self.tool("rederive", self.red(bodies=self.big()), "cap"), 2, "err", "not checked: " + CAP + "\n", "rederive cap")

    def test_back_move_refuses_a_fifo(self):
        self.one(self.tool("back_move", self.back(bodies=self.fifo), "back_move bodies"), 2, "err", "not checked: --bodies: fifo is not a regular file\n", "back_move bodies")

    def test_back_move_db_fifo_and_symlink_refused(self):
        os.symlink(self.ledger, self.p("l_link"))
        self.one(self.tool("back_move", self.back(db_=self.p("l_link")), "back_move link"), 2, "err", "not checked: l_link is not a regular file\n", "back_move link")
        r = self.tool("back_move", self.back(db_=self.fifo), "back_move fifo db")
        self.one(r, 2, "err", "not checked: needs an existing --db, --ts whole seconds above 0, a ticket and --to 0, 1, 2, 3, 4, 4R, 5 or 6\n", "back_move fifo db")

    def test_back_move_race_refused(self):
        self.one(self.race("back_move", self.p("bodies.json"), self.back(), "race bodies"), 2, "err", "not checked: --bodies: bodies.json is not a regular file\n", "race bodies")
        self.one(self.race("back_move", self.ledger, self.back(), "race db"), 2, "err", "not checked: l.db is not a regular file\n", "race db")

    def test_back_move_cap(self):
        self.one(self.tool("back_move", self.back(bodies=self.big()), "cap"), 2, "err", "not checked: --bodies: " + CAP + "\n", "back_move cap")

    # a sqlite --db is NOT capped: a valid 9 MB ledger is read by each tool that takes --db, with the same output as a small one
    def test_a_9_mb_ledger_is_read(self):
        import sqlite3
        con = sqlite3.connect(self.ledger)
        con.execute("create table pad(x blob)")
        con.execute("insert into pad values (zeroblob(?))", (9 * 1024 * 1024,))
        con.commit()
        con.close()
        self.assertGreater(os.path.getsize(self.ledger), 8 * 1024 * 1024)
        r = self.tool("seed_stage", self.seed(), "9mb seed")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '{"applied": false, "dry_run": {"moved": 0, "refused": [], "stages": {}, "steps": 0}, "kept": [], "moves": 0, "not_at_backlog": [], "not_checked": []}\n', ""))
        r = self.tool("cutover", self.cut(), "9mb cutover")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '{"applied": false, "checked_only": true, "created": 0, "rows": 1}\n', ""))
        for mod, a in (("rederive", self.red()), ("back_move", self.back())):
            r = self.tool(mod, a, "9mb " + mod)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", "not checked: ticket 1 is not in the ledger\n"), mod)

    # backup() raises (the --db is a regular file that is not a sqlite db): the copy connection and the fd are closed on that path, the tool says its one existing line, rc 2
    SPY = ("import os, sys\nsys.path.insert(0, %r)\nfrom bifrost import db, rederive, back_move\nmade = []\nreal = db.connect\n"
           "def spy(*a, **k):\n    c = real(*a, **k)\n    made.append(c)\n    return c\n"
           "db.connect = spy\nbefore = len(os.listdir('/proc/self/fd'))\n"
           "rc, lines = %s\nopen_ = 0\nfor c in made:\n    try:\n        c.execute('select 1')\n        open_ += 1\n    except Exception:\n        pass\n"
           "print(rc, lines, len(made), open_, len(os.listdir('/proc/self/fd')) - before)\n")

    def test_a_failing_backup_closes_the_copy_connection_and_the_fd(self):
        bad = self.w("notadb.db", "this is not a sqlite database, " * 20)
        for call in ("rederive.run(%r, 1, '1', {})" % bad, "back_move.run(%r, 1, '1', '0')" % bad):
            r = self.run_py(["-c", self.SPY % (ENGINE, call)], call)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, "2 ['not checked: file is not a database'] 1 0 0\n", call + " " + r.stderr)

    def test_a_failing_backup_cli_line_is_unchanged(self):
        bad = self.w("notadb.db", "this is not a sqlite database, " * 20)
        self.one(self.tool("rederive", self.red(db_=bad), "rederive bad db"), 2, "err", "not checked: file is not a database\n", "rederive bad db")
        self.one(self.tool("back_move", self.back(db_=bad), "back_move bad db"), 2, "err", "not checked: file is not a database\n", "back_move bad db")

    # differential: a valid regular input gives what the old code gave (literal outputs of the code before this part)
    def test_same_valid_inputs(self):
        r = self.tool("seed_stage", self.seed(), "same seed")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '{"applied": false, "dry_run": {"moved": 0, "refused": [], "stages": {}, "steps": 0}, "kept": [], "moves": 0, "not_at_backlog": [], "not_checked": []}\n', ""))
        r = self.tool("cutover", self.cut(), "same cutover")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, '{"applied": false, "checked_only": true, "created": 0, "rows": 1}\n', ""))
        r = self.tool("cutover", [self.p("rows.json"), "--ts", "1"], "same cutover new")
        self.assertEqual((r.returncode, json.loads(r.stdout)["created"]), (0, 1))
        for mod, a in (("rederive", self.red()), ("back_move", self.back())):
            r = self.tool(mod, a, "same " + mod)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", "not checked: ticket 1 is not in the ledger\n"), mod)
        r = self.tool("rederive", self.red(bodies=self.w("arr.json", "[1]")), "same arr")
        self.assertEqual((r.returncode, r.stderr), (2, "not checked: the bodies file is not a JSON object {ticket: body}\n"))
        r = self.tool("back_move", self.back(bodies=self.w("bad.json", "{bad")), "same bad")
        self.assertEqual((r.returncode, r.stderr), (2, "not checked: --bodies: Expecting property name enclosed in double quotes: line 1 column 2 (char 1)\n"))


if __name__ == "__main__":
    unittest.main()
