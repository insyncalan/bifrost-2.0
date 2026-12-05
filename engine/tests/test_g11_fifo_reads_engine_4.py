"""FIFO group 2 part F2b: the engine misc readers refuse a non-regular input file BEFORE opening it (open() / sqlite3.connect() on a FIFO with no writer blocks forever):
stage_events_import --movements, panel.ticket_panel(db), qa_glue._text, controls.read_evidence and pause_view, drift.read_closed_log (drift_daily --closed-log).
Each call runs as a subprocess under a 20 s timeout. Fakes only; no git, no sleep."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIG = 8 * 1024 * 1024 + 1


def run(code, *args):
    try:
        return subprocess.run([sys.executable, "-c", "import sys, json\nsys.path.insert(0, %r)\n%s" % (ENGINE, code)] + list(args),
                              cwd=ENGINE, capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise AssertionError("HANG (timeout 20 s): " + code.splitlines()[0])


MOVE = "from bifrost import stage_events_import as m\nsys.exit(m.main(['--movements', sys.argv[1], '--swap', '1700000000', '--dry']))"
PANEL = "from bifrost import panel\nprint(json.dumps(panel.ticket_panel(sys.argv[1], 'T-1')))"
TEXT = "from bifrost import qa_glue\nprint(json.dumps(qa_glue._text(sys.argv[1])))"
EVID = "from bifrost import controls\nprint(json.dumps(controls.read_evidence(sys.argv[1])))"
PAUSE = "from bifrost import controls\nprint(json.dumps(controls.pause_view(sys.argv[1], 'sweep')))"
DRIFT = "from bifrost import drift\nprint(json.dumps(drift.read_closed_log(sys.argv[1])))"
NOT_CHECKED_ROW = [{"event": "not checked", "head": None, "result": "not checked", "time": None}]


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.d = self._td.name
        self.fifo = self.p("fifo")
        os.mkfifo(self.fifo)
        self.link = self.p("link")
        os.symlink(self.fifo, self.link)

    def p(self, n):
        return os.path.join(self.d, n)

    def w(self, n, text):
        with open(self.p(n), "w", encoding="utf-8") as fh:
            fh.write(text)
        return self.p(n)

    def sparse(self, n="big"):
        with open(self.p(n), "wb") as fh:
            fh.truncate(BIG)
        return self.p(n)

    def db(self, n="ok.db", pad=0):
        con = sqlite3.connect(self.p(n))
        con.execute("create table event_log(seq integer primary key,kind,result,head,actor,time_dubai,body,evidence,ticket)")
        con.execute("insert into event_log(kind,result,head,time_dubai,body,ticket) values('MERGED','pass','abc','10:00','{}','T-1')")
        if pad:
            con.execute("create table pad(x)")
            con.execute("insert into pad values(?)", ("x" * pad,))
        con.commit()
        con.close()
        return self.p(n)

    def race(self, code, victim, regular):
        """The FIRST os.open swaps the path for a FIFO, then calls the real os.open: the open must not hang."""
        pre = ("import os\nreal = os.open\nstate = {'n': 0}\n"
               "def fake(path, *a, **k):\n"
               "    if state['n'] == 0:\n"
               "        state['n'] = 1\n"
               "        os.unlink(%r)\n        os.mkfifo(%r)\n"
               "    return real(path, *a, **k)\n"
               "os.open = fake\n") % (victim, victim)
        self.assertTrue(os.path.isfile(regular))
        return run(pre + code, regular)


class Movements(Base):
    WORD = "NOT CHECKED: movements file not read: "

    def test_fifo_and_symlink_to_fifo(self):
        for f in (self.fifo, self.link):
            r = run(MOVE, f)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (2, self.WORD + "OSError\n", ""), f)

    def test_sparse_over_cap_one_line(self):
        r = run(MOVE, self.sparse())
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, self.WORD + "ValueError\n", ""))

    def test_valid_file_unchanged(self):
        f = self.w("m.jsonl", '{"t": 1, "row": "T-1", "from": "a", "to": "b"}\r\n\n{"x": "a b"}\nnot json\n')
        r = run("from bifrost import stage_events_import as m\nprint(json.dumps(m.read_lines(sys.argv[1])))", f)
        self.assertEqual(json.loads(r.stdout), [{"t": 1, "row": "T-1", "from": "a", "to": "b"}, {"x": "a b"}, None])

    def test_race_text_family(self):
        f = self.w("m.jsonl", '{"t": 1}\n')
        r = self.race(MOVE, f, f)
        self.assertEqual((r.returncode, r.stdout), (2, self.WORD + "OSError\n"))


class Panel(Base):
    def test_fifo_and_symlink_to_fifo_not_checked_row(self):
        for f in (self.fifo, self.link):
            r = run(PANEL, f)
            self.assertEqual((r.returncode, json.loads(r.stdout)), (0, NOT_CHECKED_ROW), f)

    def test_valid_db_unchanged_and_9mb_db_read(self):
        for pad in (0, 9 * 1024 * 1024):
            r = run(PANEL, self.db("p%d.db" % pad, pad))
            self.assertEqual(json.loads(r.stdout), [{"event": "MERGED", "head": "abc", "result": "pass", "time": "10:00", "pr": None, "merge_sha": None}], r.stderr)

    def test_missing_and_not_a_db_stay_not_checked(self):
        for f in (self.p("none.db"), self.w("junk.db", "not a database" * 100)):
            self.assertEqual(json.loads(run(PANEL, f).stdout), NOT_CHECKED_ROW)

    def test_race_sqlite_family(self):
        f = self.db()
        r = self.race(PANEL, f, f)
        self.assertEqual(json.loads(r.stdout), NOT_CHECKED_ROW, r.stderr)


class QaGlue(Base):
    def test_fifo_symlink_sparse_is_none_valid_unchanged(self):
        for f in (self.fifo, self.link, self.sparse()):
            r = run(TEXT, f)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "null\n", ""), f)
        self.assertEqual(json.loads(run(TEXT, self.w("v.txt", "QA 1 abcd1234 PASS ok\n")).stdout), "QA 1 abcd1234 PASS ok\n")


class Controls(Base):
    REF = "REFUSED: the evidence file is not readable"

    def test_evidence_refused_and_valid(self):
        for f in (self.fifo, self.link, self.sparse()):
            self.assertEqual(json.loads(run(EVID, f).stdout), [None, self.REF], f)
        r = run(EVID, self.w("e.txt", "a\nb\n\nc\n"))
        import hashlib
        self.assertEqual(json.loads(r.stdout), [{"evidence_sha256": hashlib.sha256(b"a\nb\n\nc\n").hexdigest(), "evidence_lines": 3}, None])

    def test_pause_view_refused_and_valid(self):
        ctl = self.p("ctl")
        os.mkdir(ctl)
        open(os.path.join(ctl, "controls.live"), "w").close()
        pf = os.path.join(ctl, "sweep.pause")
        os.mkfifo(pf)
        want = ["unreadable", ["NOT CHECKED: sweep: the pause file cannot be read (OSError), counted as paused"]]
        self.assertEqual(json.loads(run(PAUSE, ctl).stdout), want)
        os.unlink(pf)
        with open(pf, "wb") as fh:
            fh.truncate(BIG)
        want[1][0] = want[1][0].replace("OSError", "ValueError")
        self.assertEqual(json.loads(run(PAUSE, ctl).stdout), want)
        with open(pf, "w") as fh:
            json.dump({"by": "x", "reason": "y"}, fh)
        self.assertEqual(json.loads(run(PAUSE, ctl).stdout), ["paused", ["sweep paused by x: y"]])


class Drift(Base):
    def test_closed_log_refused_and_valid(self):
        for f in (self.fifo, self.link, self.sparse()):
            r = run(DRIFT, f)
            self.assertEqual((r.returncode, r.stdout), (0, "null\n"), f)
        self.assertEqual(json.loads(run(DRIFT, self.w("c.jsonl", '{"ticket": "T-1"}\nbad\n[1]\n')).stdout), [{"ticket": "T-1"}])


if __name__ == "__main__":
    unittest.main()
