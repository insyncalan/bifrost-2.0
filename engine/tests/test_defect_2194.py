"""Row 2194 (Bifrost 2.0 headless pipeline): drift_hourly, builder_assign and auto_stamp take hostile or empty inputs as clean.
Stubs and tmp dirs only: no live KV, no GitHub, no real stamp, no real builder write.
Parts of the row text that would contradict an existing assert (see the row 2194 build report) are NOT in this file."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import builder_assign, db, kv_ledger  # noqa: E402
import auto_stamp_tick as tick  # noqa: E402
import builder_assign_tick as bat  # noqa: E402
import drift_hourly as dh  # noqa: E402
import shadow_daily as sd  # noqa: E402
from test_g11_auto_stamp import BODY, CODES  # noqa: E402
from test_defect_2214 import StubKV, fact, lint, PY, LOGGER  # noqa: E402

PLAN = "insyncalan/clark-plan"
OK_PRINT = ";print('{\"ok\": true}')"      # the valid success result of a write command


def card(n, status="1 Ready for Build"):
    return {"type": "Issue", "status": status, "release": None, "content": {"repository": PLAN, "number": n}}


class Stub:
    def __init__(self, rows):
        self._rows, self.closed = rows, False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return []

    def close(self):
        self.closed = True


class FakeKV:
    def __init__(self, r):
        self.r = r

    def rows(self):
        return self.r

    def get(self, t):
        return (self.r[t], 5) if t in self.r else None

    def failed_lines(self):
        return []

    def close(self):
        pass


def run_hourly_main(args, rows, board_items):
    d = tempfile.mkdtemp()
    bj = os.path.join(d, "b.json")
    with open(bj, "w") as f:
        json.dump(board_items, f)
    out = io.StringIO()
    with mock.patch.object(kv_ledger, "cli_open", lambda name: Stub(rows)), contextlib.redirect_stdout(out):
        rc = dh.main(["--kv", "--stale-declared-not-read", "--board-json", bj] + args, clock=lambda: 100)
    return rc, out.getvalue()


class AP1(unittest.TestCase):
    def test_drift_hourly_empty_kv_released_ticket_and_duplicates(self):
        # an emptied KV with a 50-card board is NOT CHECKED, rc 2, never "diffs=50 alerts=0 rc 0"
        rc, out = run_hourly_main([], {}, [card(n) for n in range(1, 51)])
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: the KV holds 0 rows", out)
        # the pure check says the same
        o = dh.kv_hourly({}, {str(n): {"status": "1 Ready for Build", "release": None} for n in range(1, 51)})
        self.assertTrue(any("0 rows" in x for x in o["not_checked"]))
        self.assertGreater(o["read_failed"], 0)
        # --db: a ledger row at stage 7 prints a NOT CHECKED line and is rc 2
        d = tempfile.mkdtemp()
        path = os.path.join(d, "l.db")
        con = db.migrate(db.connect(path))
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES ('T1', 1, 7, NULL, 'active', '{}', 1)")
        con.commit()
        con.close()
        bj = os.path.join(d, "b.json")
        with open(bj, "w") as f:
            json.dump([card(1)], f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = dh.main(["--db", path, "--board-json", bj], clock=lambda: 100)
        self.assertEqual(rc, 2, out.getvalue())
        self.assertIn("NOT CHECKED", out.getvalue())
        self.assertIn("unknown stage 7", out.getvalue())
        # board_from_items refuses two cards for one issue
        self.assertIsNone(sd.board_from_items([card(5, "1 Ready for Build"), card(5, "0 Backlog")], unique=True))
        # and drift_hourly turns that into NOT CHECKED rc 2
        d2 = tempfile.mkdtemp()
        bj2 = os.path.join(d2, "b.json")
        with open(bj2, "w") as f:
            json.dump([card(5), card(5, "0 Backlog")], f)
        out = io.StringIO()
        with mock.patch.object(kv_ledger, "cli_open", lambda name: Stub({"5": {"stage": 1, "stage_numbering": 2}})), contextlib.redirect_stdout(out):
            rc = dh.main(["--kv", "--stale-declared-not-read", "--board-json", bj2], clock=lambda: 100)
        self.assertEqual(rc, 2, out.getvalue())

    def test_a_card_on_another_repo_with_the_same_number_is_no_duplicate(self):
        other = {"type": "Issue", "status": "0 Backlog", "release": None, "content": {"repository": "x/y", "number": 5}}
        self.assertEqual(sd.board_from_items([card(5), other], unique=True), {"5": {"status": "1 Ready for Build", "release": None}})


class AP2(unittest.TestCase):
    def go(self, rows, picked, builders, live=True):
        calls = []
        r = builder_assign.assign(rows, picked, builders, live=live, write=calls.append if live else None, notify=lambda i: None)
        return r, calls

    def test_builder_assign_lists_unpicked_and_checks_names(self):
        # 1. an unpicked ticket is listed in the report with its reason (picked list injected: not in it)
        with tempfile.TemporaryDirectory() as d:
            b = os.path.join(d, "b.json")
            with open(b, "w") as f:
                json.dump(["cap"], f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = bat.main(["1901", "9999", "--builders", b], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), picked=["1901"])
            rep = json.loads(out.getvalue())
            self.assertEqual([u["ticket"] for u in rep["unpicked"]], ["9999"])
            self.assertTrue(rep["unpicked"][0]["why"])
            # 2. a run with no input file, picked from the pickup plan, is NOT CHECKED rc 2
            out = io.StringIO()
            with mock.patch.object(bat, "picked_of", lambda kvl, t, h, q, a, unpicked=None: ([], [])), contextlib.redirect_stdout(out):
                rc = bat.main(["1", "9999", "--builders", b, "--head", "a" * 40, "--quote", "q"], kvl=FakeKV({"1": {"stage": 1, "stage_numbering": 2}}))
            self.assertEqual(rc, 2, out.getvalue())
            rep = json.loads(out.getvalue())
            self.assertTrue(any("no pickup input file" in x["why"] for x in rep["not_checked"]), rep)
        # 3. guarded_writer re-checks the stage on the fresh row
        from tests import kvfake_merge as fk
        row = {"stage": 1, "stage_numbering": 2, "title": "t", "src": "s", "by": "x", "ts": "2026-12-02T00:00:00+00:00"}
        k = fk.kvl({"7": dict(row, stage=2)})
        _, rev = k.get("7")
        with self.assertRaises(kv_ledger.NotChecked):
            bat.guarded_writer(k)({"ticket": "7", "builder": "cap", "rev": rev})
        self.assertEqual(k.bucket.updates, [])
        # 4. hostile builder names are never assigned (newline, quote, ESC, path, inner space, too long, empty after strip)
        for bad in ("Wanda\n--apply", "a'b; rm -rf ~", "\x1b[2J", "../../x", "a b", "x" * 200, "B1;B2", "١"):
            r, calls = self.go({"1901": {"stage": 1, "stage_numbering": 2}}, ["1901"], [bad])
            self.assertEqual(calls, [], repr(bad))
            self.assertTrue(r["not_checked"], repr(bad))
            self.assertEqual(r["assigned"], [], repr(bad))
        # non-strings next to a good name are listed NOT CHECKED, the good name still works
        r, calls = self.go({"1901": {"stage": 1, "stage_numbering": 2}}, ["1901"], [None, 5, ["B"], {"a": 1}, "stark"])
        self.assertEqual([c["builder"] for c in calls], ["stark"])
        self.assertTrue(any("not a name" in x["why"] for x in r["not_checked"]), r["not_checked"])
        # surrounding blanks are stripped, a repeat is one builder; 'Cap' is NOT lower-cased and is dropped NOT CHECKED (the roster is lower case, exact)
        self.assertEqual(builder_assign._names([" cap ", "cap"]), ["cap"])
        self.assertEqual(builder_assign._names(["Cap", "CAP", "B1", "a"]), [])


class AP3(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = lambda n: os.path.join(self.d, n)
        self.lines = []
        m = mock.patch.object(tick, "open_kv", lambda: StubKV({str(i): {"owner": "cap"} for i in range(20)}))
        m.start()
        self.addCleanup(m.stop)

    def facts(self, items):
        with open(self.p("f.json"), "w") as f:
            json.dump(items, f)
        return self.p("f.json")

    def run_tick(self, *a):
        return tick.main(list(a), out=self.lines.append)

    def dry3(self, f):
        for _ in range(3):
            self.run_tick("--facts", f, "--state", self.p("st.json"))

    def live(self, f, req="me", write=None):
        w = write or [PY, "-c", LOGGER + OK_PRINT + ";import os;open(sys.argv[2],'a').write(os.environ.get('AUTO_STAMP_REQUESTER','')+'\\n')", self.p("w.log"), self.p("env.log")]
        s = [PY, "-c", LOGGER, self.p("s.log")]
        return self.run_tick("--facts", f, "--state", self.p("st.json"), "--kv", "--live", "--requester", req, "--write-cmd", json.dumps(w), "--send-cmd", json.dumps(s))

    def log(self, n):
        return open(self.p(n)).read().splitlines() if os.path.exists(self.p(n)) else []

    def test_auto_stamp_validates_ids_requester_and_write_result(self):
        # ids: a number-looking id that is not a plain positive integer is refused (0, negative, 12.5, 1e3, bool); plain ids still pass
        for bad in (0, -1, 12.5, True, "12.5", "-1", "1e3", "", " ", "12\n", "١٢", "0", "1.", ".5"):
            self.lines.clear()
            f = self.facts([fact(bad)])
            self.assertEqual(self.run_tick("--facts", f), 2, repr(bad))
            self.assertFalse([l for l in self.lines if l.startswith("stamp ")], repr(bad))
        # requester: a space, a newline, a metachar or a long name passes no live gate; nothing is written
        f = self.facts([fact("9")])
        self.dry3(f)
        for bad in (" ", "a b", "x\ny", "$(id)", "x" * 100, "\x1b[2J"):
            self.assertEqual(self.live(f, req=bad), 2, repr(bad))
            self.assertEqual(self.log("w.log"), [], repr(bad))
        # requester is used: the good name is handed to the write command
        self.assertIn(self.live(f, req="me"), (0, 1))
        self.assertEqual(self.log("env.log"), ["me"])
        # write result: a write command that prints a failure on stdout is a failed write, key not marked
        os.remove(self.p("st.json"))
        self.dry3(f)
        failer = [PY, "-c", "import sys;sys.stdin.read();print('{\"ok\": false, \"error\": \"nope\"}')"]
        self.assertEqual(self.live(f, write=failer), 2)
        self.assertTrue(any("write failed" in l for l in self.lines), self.lines)
        # the sweep has a time budget shorter than the wrapper's 120 s, minus the 10 s kill grace, and each call is within it
        self.assertLessEqual(tick.TIMEOUT, tick.SWEEP_BUDGET)
        self.assertLess(tick.SWEEP_BUDGET + 10, 120)
        # an used-up budget lets no call start (no double stamp after a slow sweep)
        os.remove(self.p("st.json"))
        self.dry3(f)
        for n in ("w.log", "s.log"):
            if os.path.exists(self.p(n)):
                os.remove(self.p(n))
        with mock.patch.object(tick, "SWEEP_BUDGET", 0):
            self.assertEqual(self.live(f), 2)
        self.assertEqual(self.log("w.log") + self.log("s.log"), [])


class Round2(AP3):
    """Round 2 (Romanoff 15:11): one roster in one place, and a write command that prints no valid success result is a failed write."""

    def test_roster_is_one_place_exact_lower_case(self):
        self.assertEqual(builder_assign.ROSTER, ("cap", "banner", "stark", "parker", "wanda"))
        for n in builder_assign.ROSTER:
            self.assertTrue(builder_assign.roster_ok(n), n)
        for n in ("Cap", "CAP", " cap", "B1", "", None, 5, "cap\n", "capx"):
            self.assertFalse(builder_assign.roster_ok(n), repr(n))
        self.assertFalse(hasattr(bat, "ROSTER"))      # not a second copy in the tool
        r, calls = AP2.go(self, {"1901": {"stage": 1, "stage_numbering": 2}}, ["1901"], ["Cap", "B1", "wanda"])
        self.assertEqual([c["builder"] for c in calls], ["wanda"])
        self.assertTrue(any("roster" in x["why"] for x in r["not_checked"]), r["not_checked"])      # one line for the dropped entries (same text is listed once)
        with tempfile.TemporaryDirectory() as d:      # through the tool
            b = os.path.join(d, "b.json")
            with open(b, "w") as f:
                json.dump(["Cap", "parker"], f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = bat.main(["1901", "--builders", b], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), picked=["1901"])
            rep = json.loads(out.getvalue())
            self.assertEqual((rc, rep["assigned"]), (2, [{"ticket": "1901", "builder": "parker"}]))
            self.assertTrue(any("roster" in x["why"] for x in rep["not_checked"]), rep)

    def test_a_bare_true_write_is_a_failed_write(self):
        f = self.facts([fact("9")])
        self.dry3(f)
        for bad in ([PY, "-c", "pass"], [PY, "-c", "import sys;sys.stdin.read();print('written')"], [PY, "-c", "print('{\"ok\": 1}')"], [PY, "-c", "print('[true]')"]):
            self.lines.clear()
            self.assertEqual(self.live(f, write=bad), 2, bad)
            self.assertTrue(any("write failed" in l for l in self.lines), self.lines)
            self.assertEqual(json.load(open(self.p("st.json")))["done"], [], bad)      # the key is not kept
            self.assertFalse(any("written=1" in l for l in self.lines), self.lines)
        self.lines.clear()
        self.assertEqual(self.live(f, write=[PY, "-c", "import sys;sys.stdin.read();print('{\"ok\": true}')"]), 0)
        self.assertTrue(any("written=1" in l for l in self.lines), self.lines)


class AP4(unittest.TestCase):
    def test_valid_inputs_still_pass_2194(self):
        # a KV with rows and the same tickets on the board: clean, rc 0
        rows = {str(n): {"stage": 1, "stage_numbering": 2} for n in range(1, 4)}
        rc, out = run_hourly_main([], rows, [card(n) for n in range(1, 4)])
        self.assertEqual(rc, 0, out)
        self.assertIn("diffs=0 stale=declared_not_read alerts=0 not_checked=0", out)
        # a roster-style builder and a valid ticket id: assigned, rc 0
        with tempfile.TemporaryDirectory() as d:
            b = os.path.join(d, "b.json")
            with open(b, "w") as f:
                json.dump(["parker", "wanda"], f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = bat.main(["1901", "--builders", b], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), picked=["1901"])
            rep = json.loads(out.getvalue())
            self.assertEqual((rc, rep["assigned"], rep["not_checked"]), (0, [{"ticket": "1901", "builder": "parker"}], []))
        # a plain ticket id stamps in shadow, rc 0
        lines = []
        d = tempfile.mkdtemp()
        f = os.path.join(d, "f.json")
        json.dump([fact("12")], open(f, "w"))
        self.assertEqual(tick.main(["--facts", f], out=lines.append), 0)
        self.assertTrue(any(l.startswith("stamp 12") for l in lines))


class AP5(unittest.TestCase):
    def test_this_row_leaves_the_done_key_timing_to_2178(self):
        # the write-ahead persist (before the call) stays exactly as it is: the state file already holds the key when the write command runs
        d = tempfile.mkdtemp()
        st, f = os.path.join(d, "st.json"), os.path.join(d, "f.json")
        json.dump([fact("9")], open(f, "w"))
        seen = []
        probe = "import sys,json;sys.stdin.read();print(open(%r).read(),file=sys.stderr);open(%r,'a').write(open(%r).read()+'\\n');print('{\"ok\": true}')" % (st, os.path.join(d, "seen.log"), st)
        with mock.patch.object(tick, "open_kv", lambda: StubKV({"9": {"owner": "cap"}})):
            for _ in range(3):
                tick.main(["--facts", f, "--state", st], out=seen.append)
            tick.main(["--facts", f, "--state", st, "--kv", "--live", "--requester", "me", "--write-cmd", json.dumps([PY, "-c", probe]), "--send-cmd", json.dumps([PY, "-c", LOGGER, os.path.join(d, "s.log")])], out=seen.append)
        first = json.loads(open(os.path.join(d, "seen.log")).read().splitlines()[0])
        self.assertTrue(any(k.startswith("stamp|9|") for k in first["done"]), first)
        self.assertEqual(json.load(open(st))["done"].count(first["done"][0]), 1)


if __name__ == "__main__":
    unittest.main()
