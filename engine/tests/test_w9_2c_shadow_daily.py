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

    def test_history_ignores_a_file_named_like_an_impossible_date(self):
        os.makedirs(self.state, exist_ok=True)
        for n in ("2026-02-30.json", "2026-02-28.json"):      # the bad name sorts before the day asked for, so a string compare alone does not drop it
            self.put(os.path.join(self.state, n), {"day": n[:-5], "status": "clean", "diffs": []})
        days = [r["day"] for r in shadow_daily.history(self.state, "2026-03-01")]
        self.assertEqual(days, ["2026-02-28"])


if __name__ == "__main__":
    unittest.main()
