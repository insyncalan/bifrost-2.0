"""26-11, Q1 = B (Wanda, Bifrost design owner, 04:51, WO-M22271; PROVISIONAL, ALAN). Lang's S1 and S2b of the read F1-r4rep (Lang-read-F1-r4rep-26-11.md, table of section 2): part 1 merged (PR 2100),
the parts named 1 of 2, PR 2300 opened and closed unmerged, the parts named again with no PR open, then the count lowered to the merged count (1 of 1) by ONE PARTS_SET: with no event before it (S1),
or after an event whose first naming was another count (S2b: the event, 1 of 3, 1 of 1). Live the row is held, "titles and row disagree" (stage 2: 07:37 M20108, ruling g M20417, N8 READING M21122).
From now on the ledger marks that drop on the PARTS_SET it accepts (`drops`, as for a merged PR, ledger.py:75); in a replay only a marked one holds. A log written without the mark (as d3b871e and 70b1b0f wrote it)
folds as it did there: the row ships (stage 7). Nobody types the mark."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from test_f1_lang_26_11 import N, PCC, PRE, SAYS, SHIP  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

S1 = (N(1, 2), N(1, 1))
S2B = (N(1, 2), PCC, N(1, 3), N(1, 1))


def marks(con):
    return [json.loads(r[0]).get("drops") for r in con.execute("SELECT event FROM events ORDER BY seq") if '"PARTS_SET"' in r[0]]


def written(steps, mark):
    """The log of the row as d3b871e/70b1b0f took it (the drop accepted, the row shipped and closed), written raw; `mark`: the last PARTS_SET carries the ledger's mark."""
    t = XT(7)
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    rest = [*PRE, *steps, *SHIP, ("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed"})]
    last = max(i for i, (_, ev) in enumerate(rest) if ev["kind"] == "PARTS_SET")
    for n, (by, ev) in enumerate(rest):
        ts = t.ts + 60 * (n + 1)
        ev = dict(ev, **({"seen_ts": ts} if ev["kind"] == "ISSUE_OBSERVED" else {}), **({"drops": "ledger"} if mark and n == last else {}))
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)", ("T", db.canon(ev), by, f"x{n}", ts, "{}", "S6", "S6"))
    return con


class Live(unittest.TestCase):
    def held(self, steps):
        t = L(7)
        for by, ev in (*PRE, *steps):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertEqual(t.s["stage"], 2)
        self.assertIn(SAYS, t.s["blocked_by"] or "")
        self.assertEqual(marks(t.con)[-1], "ledger")
        self.assertEqual(marks(t.con)[:-1], [None] * (len(marks(t.con)) - 1))
        for by, ev in SHIP:
            t.do(by, dict(ev))
        self.assertEqual(t.s["stage"], 2)
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["stage"], 2)

    def test_s1_held_and_marked(self):
        self.held(S1)

    def test_s2b_held_and_marked(self):
        self.held(S2B)

    def test_nobody_types_it(self):
        t = L(7)
        for by, ev in (*PRE, N(1, 2)):
            self.assertIsNone(t.do(by, dict(ev)))
        self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9", "drops": "ledger"}))
        self.assertEqual(marks(t.con)[-1], None)
        self.assertTrue(t.rebuilt_equal())


class Replay(unittest.TestCase):
    def rebuilt(self, steps, mark):
        con = written(steps, mark)
        ledger.rebuild(con, XE)
        once = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], once)
        return view(ledger.load_state(con, "T"))

    def test_an_old_log_folds_as_it_did(self):
        for name, steps in (("S1", S1), ("S2b", S2B)):
            s = self.rebuilt(steps, mark=False)
            self.assertEqual((s["stage"], s["blocked_by"], (s["closed"] or {}).get("kind")),(7, None, "shipped"), name)

    def test_a_marked_one_holds(self):
        for name, steps in (("S1", S1), ("S2b", S2B)):
            s = self.rebuilt(steps, mark=True)
            self.assertEqual(s["stage"], 2, name)
            self.assertIn(SAYS, s["blocked_by"] or "", name)


if __name__ == "__main__":
    unittest.main()
