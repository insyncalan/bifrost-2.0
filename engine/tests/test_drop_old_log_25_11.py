"""25-11 12:35, the Head (M20919), repair of 7ff1489 (ruling g, PROVISIONAL): a log of older code that dropped a part by ONE PARTS_SET folds as it did (the row is at 6 with it, and what came after it stands). Only the PARTS_SET that the ledger wrote since g holds the row at 5 in a replay: the ledger marks it; nobody types the mark.
The ruling is not weakened on a live row (test_drop_twice_25_11, unedited by this change)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

DROP = {"kind": "PARTS_SET", "x": 1, "y": 1}
DONE = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}
TAG = [("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True})]
PM = ("Product Manager", DONE)


def old(*events):
    """As 8d527d8 and older wrote it: raw rows with no mark."""
    t = XT(7, parts=(1, 2))
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    for n, (by, ev) in enumerate((("Head", DROP), *events)):
        ts = t.ts + 60 * (n + 1)
        ev = dict(ev, **({"since": t.ts + 60} if ev["kind"] == "STUCK_ALERT" and "since" not in ev else {}), **({"seen_ts": ts} if ev["kind"] == "ISSUE_OBSERVED" else {}))
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", ("T", db.canon(ev), by, f"x{n}", ts, "{}", "S6", "S6"))
    return con


class OldLog(unittest.TestCase):
    def folded(self, *events):
        con = old(*events)
        ledger.rebuild(con, XE)
        once = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], once)
        return view(ledger.load_state(con, "T"))

    def test_the_drop_alone_and_the_release_after_it(self):
        self.assertEqual(self.folded()["stage"], 6)
        self.assertEqual(self.folded(PM)["stage"], 6)
        s = self.folded(PM, *TAG)
        self.assertEqual((s["stage"], s["blocked_by"]), (7, None))

    def test_what_was_tied_to_the_stage(self):
        self.assertEqual(self.folded(("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "stage": 6}))["stage"], 6)
        shards = [("CI", {"kind": "SHARD_FAILED", "cause": "x"})] * 5
        s = self.folded(*shards, ("Head", {"kind": "LOOP_RESOLVED", "stage": 6, "reason": "r"}))
        self.assertEqual(s["stage"], 6)
        s = self.folded(PM, *TAG, ("CI", {"kind": "ISSUE_OBSERVED", "state": "closed"}))
        self.assertEqual(s["closed"]["kind"], "shipped")

    def test_the_next_one_is_by_today_s_rule(self):
        con = old(PM)
        ledger.rebuild(con, XE)
        for n, (x, y, stage) in enumerate(((1, 2, 5), (1, 1, 5), (1, 1, 6))):
            ev = {"kind": "PARTS_SET", "x": x, "y": y, **({"follow_up_id": "T9"} if y > 1 else {})}
            r = ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": "Head", "order_ref": f"n{n}", "ts": 1_800_000_000 + n}, XE)
            self.assertEqual((r["status"], view(ledger.load_state(con, "T"))["stage"]), ("accepted", stage), (n, r))
        was = [tuple(r)[:2] for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r)[:2] for r in con.execute("SELECT * FROM tickets")], was)


class Marked(unittest.TestCase):
    def two(self):
        t = L(7)
        self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}))
        return t

    def marks(self, t):
        return [json.loads(r[0]).get("drops") for r in t.con.execute("SELECT event FROM events ORDER BY seq") if '"PARTS_SET"' in r[0]]

    def test_the_ledger_marks_the_one_that_drops(self):
        t = self.two()
        for stage in (5, 6):
            self.assertIsNone(t.do("Head", dict(DROP)))
            self.assertEqual(t.s["stage"], stage)
            self.assertTrue(t.rebuilt_equal())
        self.assertEqual(self.marks(t), [None, "ledger", None])

    def test_one_that_lands_at_a_reopening_too(self):
        t = self.two()
        t.do("Head", dict(CLOSE))
        self.assertIsNotNone(t.do("Head", dict(DROP)))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], self.marks(t)), (5, [None, "ledger"]))
        self.assertTrue(t.rebuilt_equal())

    def test_nobody_types_it(self):
        t = self.two()
        self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9", "drops": "ledger"}))
        self.assertEqual(self.marks(t), [None, None])
        self.assertIsNone(t.do("Head", dict(DROP, drops="x")))
        self.assertEqual((t.s["stage"], self.marks(t)), (5, [None, None, "ledger"]))


if __name__ == "__main__":
    unittest.main()
