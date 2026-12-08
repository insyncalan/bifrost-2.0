"""W9-2c: the daily shadow runner (tools/shadow_daily.py) on fixtures, no network: a clean day, a diff day, an unreadable side; and that it writes nothing to the ledger."""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
import shadow_daily  # noqa: E402
from bifrost import db, ledger  # noqa: E402

PLAN = "insyncalan/clark-plan"


def item(n, status, release=None, kind="Issue", repo=PLAN):
    return {"status": status, "release": release, "type": kind, "content": {"number": n, "repository": repo}}


class Daily(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.db, self.state = os.path.join(t, "ledger.db"), os.path.join(t, "shadow")
        con = db.migrate(db.connect(self.db))
        ledger.submit(con, {"ticket": "7", "source": "github", "source_id": "issue:7:opened", "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": 1795809600 + 1000}, writer="Builder")      # inside 2026-11-28 Dubai: only that day has an engine event
        self.ids = [r[0] for r in con.execute("SELECT event_id FROM event_log ORDER BY event_id")]
        con.close()
        self.board = os.path.join(t, "board.json")
        self.keeper = os.path.join(t, "keeper.json")
        self.put(self.board, [item(7, "0 Backlog"), item(8, "9 PR", kind="PullRequest", repo="insyncalan/clark"), item(9, "0 Backlog", repo="insyncalan/clark")])
        self.put(self.keeper, {"tickets": {"7": {"stage": "0 Backlog", "release": None}}, "events": self.ids, "writes": []})

    @staticmethod
    def put(path, obj):
        with open(path, "w") as f:
            json.dump(obj, f)

    def go(self, day="2026-11-28", keeper=True, extra=()):
        k = json.load(open(self.keeper))
        if isinstance(k.get("events"), list):      # the Keeper's ids of THAT day: the one event is on the 28th, every other day has none (W9-2d day filter)
            k["events"] = self.ids if day == "2026-11-28" else []
            self.put(self.keeper, k)
        argv = ["--db", self.db, "--day", day, "--board-json", self.board, "--state-dir", self.state] + (["--keeper-json", self.keeper] if keeper else []) + list(extra)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = shadow_daily.main(argv)
        return rc, out.getvalue().strip()

    def dayfile(self, day="2026-11-28"):
        return json.load(open(os.path.join(self.state, day + ".json")))

    def md5(self):
        return hashlib.md5(open(self.db, "rb").read()).hexdigest()

    def test_a_clean_day_exits_0_writes_the_day_file_and_one_line_and_touches_no_ledger(self):
        before = self.md5()
        rc, line = self.go()
        self.assertEqual(rc, 0, line)
        self.assertEqual(len(line.splitlines()), 1)
        self.assertIn("CLEAN diffs=0 unexplained=0 streak=1/7", line)
        d = self.dayfile()
        self.assertEqual((d["day"], d["status"], d["diffs"]), ("2026-11-28", "clean", []))
        self.assertEqual(self.md5(), before)      # the ledger file is byte for byte the same: nothing written

    def test_a_diff_day_exits_1_restarts_the_count_and_an_explained_reason_makes_it_clean(self):
        self.assertEqual(self.go("2026-11-27")[0], 0)
        self.put(self.keeper, {"tickets": {"7": {"stage": "2 Build", "release": None}}, "events": self.ids, "writes": []})
        rc, line = self.go()
        self.assertEqual(rc, 1, line)
        self.assertIn("UNEXPLAINED", line)
        self.assertIn("streak=0/7", line)
        d = self.dayfile()
        self.assertEqual([(x["kind"], x["key"], x["engine"], x["keeper"]) for x in d["diffs"]], [("stage", "7", "0 Backlog", "2 Build")])
        os.makedirs(self.state, exist_ok=True)
        self.put(os.path.join(self.state, "reasons.json"), {"stage|7": "Keeper lags one cycle (ruled)"})
        rc, line = self.go("2026-11-29")      # the reasons were listed BEFORE this run; the 28th stays recorded as it was
        self.assertEqual(rc, 0, line)
        self.assertIn("CLEAN diffs=1 unexplained=0 streak=1/7", line)

    def test_an_unreadable_side_exits_2_not_clean_and_restarts_the_count(self):
        self.assertEqual(self.go("2026-11-27")[0], 0)
        rc, line = self.go(keeper=False)      # no Keeper side
        self.assertEqual(rc, 2, line)
        self.assertIn("NOT_CHECKED", line)
        self.assertIn("not_read=keeper side", line)
        self.assertIn("streak=0/7", line)
        self.put(self.keeper, {"tickets": {"7": {"stage": "0 Backlog", "release": None}}, "events": None, "writes": None})      # nothing records the events and writes: null, not an empty list
        self.assertEqual(self.go("2026-11-29")[0], 2)
        self.put(self.board, {"not": "a list"})      # the board unreadable
        rc, line = self.go("2026-11-30")
        self.assertEqual(rc, 2)
        self.assertIn("not_read=board", line)
        os.rename(self.db, self.db + ".gone")      # the ledger missing
        rc, line = self.go("2026-12-01")
        self.assertEqual(rc, 2)
        self.assertIn("ledger", line)

    def test_a_day_is_recorded_once_a_bad_day_is_not_overwritten_and_an_identical_rerun_is_allowed(self):
        self.put(self.keeper, {"tickets": {"7": {"stage": "2 Build", "release": None}}, "events": self.ids, "writes": []})
        self.assertEqual(self.go()[0], 1)
        first = open(os.path.join(self.state, "2026-11-28.json")).read()
        self.assertEqual(self.go()[0], 1)      # identical re-run: allowed
        os.makedirs(self.state, exist_ok=True)
        self.put(os.path.join(self.state, "reasons.json"), {"stage|7": "ruled later"})
        rc, line = self.go()      # a different result for a day already recorded as unexplained
        self.assertEqual((rc, line), (2, "shadow 2026-11-28 NOT_RECORDED day already recorded as unexplained"))
        self.assertEqual(open(os.path.join(self.state, "2026-11-28.json")).read(), first)

    def test_a_not_checked_day_is_replaced_by_one_clean_rerun_and_says_so_but_an_unexplained_day_stays(self):
        self.assertEqual(self.go(keeper=False)[0], 2)      # a blip: no Keeper side
        self.assertEqual(self.go(keeper=False)[0], 2)      # identical re-run
        rc, line = self.go()
        self.assertEqual(rc, 0, line)
        d = self.dayfile()
        self.assertEqual((d["status"], d["replaced"].startswith("not_checked at ")), ("clean", True))
        self.assertEqual(self.go()[0], 0)      # the clean day may be written again

    def test_a_ledger_path_with_a_question_mark_or_a_hash_is_opened(self):
        odd = os.path.join(self.tmp.name, "led?ger#1.db")
        os.rename(self.db, odd)
        self.db = odd
        rc, line = self.go()
        self.assertEqual(rc, 0, line)

    def test_a_day_with_no_file_restarts_the_streak(self):
        for d in ("2026-11-20", "2026-11-21", "2026-11-25", "2026-11-26"):
            self.assertEqual(self.go(d)[0], 0)
        rc, line = self.go("2026-11-27")
        self.assertIn("CLEAN diffs=0 unexplained=0 streak=3/7", line)      # 25, 26, 27: the 22nd to 24th are missing, not clean

    def test_the_board_items_keep_only_plan_issues_with_string_keys_and_a_bad_item_is_unreadable(self):
        b = shadow_daily.board_from_items([item(7, "0 Backlog", "v1"), item(8, "2 Build", kind="PullRequest"), {"status": "x", "type": None, "content": {}}])
        self.assertEqual(b, {"7": {"status": "0 Backlog", "release": "v1"}})
        self.assertIsNone(shadow_daily.board_from_items([item(7, "0 Backlog"), "junk"]))
        self.assertIsNone(shadow_daily.board_from_items([{"type": "Issue", "status": 5, "content": {"number": 7, "repository": PLAN}}]))
        self.assertIsNone(shadow_daily.board_from_items(None))



class Row2279(Daily):
    def test_safe_escapes_line_separators_and_caps_length(self):
        self.assertEqual(shadow_daily._safe("a\u2028b\x85c"), "a\\u2028b\\x85c")
        self.assertEqual(len("a\\u2028b\\x85c"), 13)
        long = shadow_daily._safe("x" * 100000)
        self.assertEqual((len(long), long), (500, "x" * 497 + "..."))
        self.assertEqual(shadow_daily._safe("x" * 500), "x" * 500)
        self.assertEqual(shadow_daily._safe("a\nb"), "a\\x0ab")

    def test_old_same_day_orphan_tmp_is_removed_young_and_foreign_kept(self):
        os.makedirs(self.state, exist_ok=True)
        names = {"2026-11-28.json.4242.tmp": 7200, "2026-11-28.json.4243.tmp": 0, "notes.tmp": 7200, "2026-11-27.json.4244.tmp": 7200}
        import time
        for n, age in names.items():
            p = os.path.join(self.state, n)
            with open(p, "w") as f:
                f.write(n)
            os.utime(p, (time.time() - age, time.time() - age))
        rc, line = self.go()
        self.assertEqual(rc, 0, line)
        left = set(os.listdir(self.state))
        self.assertNotIn("2026-11-28.json.4242.tmp", left)
        for n in ("2026-11-28.json.4243.tmp", "notes.tmp", "2026-11-27.json.4244.tmp"):
            self.assertIn(n, left)
            self.assertEqual(open(os.path.join(self.state, n)).read(), n)

    def test_history_ignores_a_file_named_like_an_impossible_date(self):
        os.makedirs(self.state, exist_ok=True)
        for n in ("2026-02-30.json", "2026-02-28.json"):      # the bad name sorts before the day asked for, so a string compare alone does not drop it
            self.put(os.path.join(self.state, n), {"day": n[:-5], "status": "clean", "diffs": []})
        days = [r["day"] for r in shadow_daily.history(self.state, "2026-03-01")]
        self.assertEqual(days, ["2026-02-28"])


if __name__ == "__main__":
    unittest.main()
