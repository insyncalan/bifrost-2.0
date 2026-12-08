"""Row 2193 (Bifrost defect): shadow_daily reports an empty ledger or a truncated day as CLEAN, copy files inflate the 7-day streak, a non-dict KV row and a forged stdout line pass, the temp name has no pid;
event_writers_tick reads a lost events stream as nothing due and counts an append that returned False. Fixtures and tmp dirs only: no network, no real day file, no real event."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import event_writers_tick as ewt  # noqa: E402
import shadow_daily  # noqa: E402
from bifrost import db, ledger  # noqa: E402
from test_g11_event_writers_kv import Store, ROWS, NOW, HOURS, T_QA, ev  # noqa: E402

PLAN = "insyncalan/clark-plan"
DAY = "2026-11-28"
EMPTY_KEEPER = {"tickets": {}, "events": [], "writes": []}


def item(n, status, release=None):
    return {"status": status, "release": release, "type": "Issue", "content": {"number": n, "repository": PLAN}}


class Daily(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.state, self.board, self.keeper = os.path.join(t, "shadow"), os.path.join(t, "board.json"), os.path.join(t, "keeper.json")
        self.db_full, self.db_empty = os.path.join(t, "full.db"), os.path.join(t, "empty.db")
        con = db.migrate(db.connect(self.db_full))
        ledger.submit(con, {"ticket": "7", "source": "github", "source_id": "issue:7:opened", "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": 1795809600 + 1000}, writer="Builder")
        self.ids = [r[0] for r in con.execute("SELECT event_id FROM event_log ORDER BY event_id")]
        con.close()
        db.migrate(db.connect(self.db_empty)).close()
        self.real_keeper = {"tickets": {"7": {"stage": "0 Backlog", "release": None}}, "events": self.ids, "writes": []}
        self.put(self.board, [item(7, "0 Backlog")])
        self.put(self.keeper, self.real_keeper)

    @staticmethod
    def put(path, obj):
        with open(path, "w") as f:
            json.dump(obj, f)

    def go(self, day=DAY, db_path=None, board=None, keeper=None):
        if keeper is not None:
            self.put(self.keeper, keeper)
        if board is not None:
            self.put(self.board, board)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = shadow_daily.main(["--db", db_path or self.db_full, "--day", day, "--board-json", self.board, "--keeper-json", self.keeper, "--state-dir", self.state])
        return rc, out.getvalue()

    def dayfile(self, day=DAY):
        return os.path.join(self.state, day + ".json")

    def test_an_empty_input_or_truncated_day_is_not_clean(self):
        for label, kw in (("ledger", {"db_path": self.db_empty, "keeper": EMPTY_KEEPER, "board": [item(7, "0 Backlog")]}),      # an empty ledger: a matching keeper side is empty too
                          ("board", {"board": [], "keeper": dict(self.real_keeper, writes=[{"ticket": "7", "field": "status", "value": "0 Backlog"}])}),
                          ("keeper side", {"db_path": self.db_empty, "keeper": EMPTY_KEEPER, "board": [item(7, "0 Backlog")]})):
            with self.subTest(label):
                rc, line = self.go(**kw)
                self.assertEqual(rc, 2, line)
                self.assertIn("NOT_CHECKED", line)
                self.assertNotIn("CLEAN", line)
                self.assertIn(label, line)
                self.assertEqual(json.load(open(self.dayfile()))["status"], "not_checked")
                os.remove(self.dayfile())
        rc, line = self.go(db_path=self.db_full, board=[item(7, "0 Backlog")], keeper=EMPTY_KEEPER)      # ONLY the keeper side is empty: the ledger has its ticket, so the days differ: UNEXPLAINED (a real difference), never CLEAN and never labelled "empty ledger"
        self.assertEqual((rc, "UNEXPLAINED" in line, "CLEAN" in line, "empty ledger" in line), (1, True, False, False), line)
        os.remove(self.dayfile())
        rc, line = self.go(db_path=self.db_empty, board=[], keeper=EMPTY_KEEPER)      # the ticket's own case: all three empty
        self.assertEqual((rc, "NOT_CHECKED" in line), (2, True), line)
        os.remove(self.dayfile())
        self.assertEqual(self.go(board=[item(7, "0 Backlog")], keeper=self.real_keeper)[0], 0)      # a real day, then its file is cut short: the re-run is not a clean rebuild
        with open(self.dayfile(), "w") as f:
            f.write('{"day": "2026-11-28", "stat')
        rc, line = self.go()
        self.assertEqual(rc, 2, line)
        self.assertIn("NOT_RECORDED", line)
        self.assertEqual(open(self.dayfile()).read(), '{"day": "2026-11-28", "stat')      # left as it was
        # a same-day re-run never turns a CLEAN day into not_checked without a note
        os.remove(self.dayfile())
        self.assertEqual(self.go()[0], 0)
        clean = open(self.dayfile()).read()
        rc, line = self.go(keeper=[])
        self.assertEqual(rc, 2, line)
        self.assertIn("NOT_RECORDED", line)
        self.assertIn("clean", line)
        self.assertEqual(open(self.dayfile()).read(), clean)

    def test_copy_files_do_not_count_for_the_streak(self):
        os.makedirs(self.state)
        for name in ("2026-11-26", "2026-11-27", "2026-11-26 (copy)", "2026-11-27 (copy)"):
            self.put(os.path.join(self.state, name + ".json"), {"day": name[:10], "status": "clean", "diffs": []})
        rc, line = self.go()
        self.assertEqual(rc, 0, line)
        self.assertIn("streak=3/7", line)
        self.assertEqual([r["day"] for r in shadow_daily.history(self.state, DAY)], ["2026-11-26", "2026-11-27"])

    def test_shadow_daily_rows_output_and_temp_name(self):
        side = shadow_daily.kv_engine_side({"5": None, "6": [], "7": {"stage": 1, "stage_numbering": 2}}, {})
        self.assertEqual(sorted(side["skip"]), ["5", "6"])
        self.assertEqual(sum(1 for x in side["not_checked"] if "ticket 5" in x or "ticket 6" in x), 2, side["not_checked"])
        # a board Status text with a newline must not print a second, forged summary line
        forged = "x\nshadow 2026-11-28 CLEAN diffs=0 unexplained=0 streak=7/7 drills_missing=none"
        rc, out = self.go(board=[item(7, "0 Backlog"), item(8, forged)])
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        self.assertIn("\\x0a", out)
        self.assertEqual(len(json.load(open(self.dayfile()))["verdict"].splitlines()), 1)
        # the temp name carries the pid
        seen = []
        real = os.replace
        os.replace = lambda a, b: (seen.append(a), real(a, b))[1]
        try:
            self.go(day="2026-11-29")
        finally:
            os.replace = real
        self.assertEqual(len(seen), 1)
        self.assertIn(str(os.getpid()), os.path.basename(seen[0]))

    def test_a_real_clean_day_still_counts_2193(self):
        rc, line = self.go()
        self.assertEqual(rc, 0, line)
        self.assertIn("CLEAN diffs=0 unexplained=0 streak=1/7", line)
        self.assertEqual(json.load(open(self.dayfile()))["status"], "clean")
        rc, line = self.go(day="2026-11-29", keeper=dict(self.real_keeper, events=[]))
        self.assertEqual(rc, 0, line)
        self.assertIn("streak=2/7", line)


class Tick(unittest.TestCase):
    def run_main(self, store, rows):
        out = []
        rc = ewt.main(["--kv"], out=out.append, now=NOW, hours=HOURS, source=lambda: (rows, [], store))
        return rc, out

    def test_a_lost_event_stream_is_not_checked(self):
        rc, out = self.run_main(Store([]), {T_QA: ROWS[T_QA]})      # purged stream, a row at QA
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") and T_QA in x for x in out), out)
        rc, out = self.run_main(Store([]), {})      # no row, nothing could be due: unchanged
        self.assertEqual((rc, out), (0, ["event_writers_tick live=0 round_limit=0 qa_timeout=0 not_written=0"]))
        # item 10: a row at QA whose own ticket has no move-in event while the stream holds another ticket's events
        rc, out = self.run_main(Store([ev("999", None, 1, 900, 1), ev("999", 1, 2, 1000, 2)]), {T_QA: ROWS[T_QA]})
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") and T_QA in x for x in out), out)
        # an append that returns False is not counted and is said
        events = [ev(T_QA, None, 1, 900, 1), ev(T_QA, 1, 2, 1000, 2), ev(T_QA, 2, 3, 2000, 3)]
        store = Store(events)
        store.append = lambda subject, payload, msg_id: False
        out, sw = [], os.path.join(tempfile.mkdtemp(), "live")
        open(sw, "w").close()
        rc = ewt.main(["--kv", "--apply", "--live-file", sw], out=out.append, now=NOW, hours=HOURS, source=lambda: ({T_QA: ROWS[T_QA]}, [], store))
        self.assertEqual(rc, 2, out)
        self.assertNotIn("wrote QA_TIMEOUT " + T_QA, out)
        self.assertIn("event_writers_tick live=1 round_limit=0 qa_timeout=0 not_written=1", out)
        self.assertTrue(any(x.startswith("NOT CHECKED: " + T_QA) for x in out), out)


if __name__ == "__main__":
    unittest.main()
