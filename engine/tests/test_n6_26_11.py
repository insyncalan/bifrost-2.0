"""26-11, N6 (HELD-LIST.md:32): in an old log, part 2 of 2 merged while loop 3 of the open part is escalated. Before: the wholly merged row showed stage 3 ("escalated to Head after 3 attempts ...")
until LOOP_RESOLVED. PROVISIONAL, ALAN (Wanda 26-11 07:37, WO-M22713, on the 08:00 retro): "N6 show stage 6 and keep the escalation listed until resolved". Built: the row shows
the stage and the reason of the same row merged with nothing escalated; the escalation stays in loops["3"] and in /api/escalations (readapi.escalations, kind "loop", loop_stage 3)
until LOOP_RESOLVED at stage 3. The live door still refuses that merge (unchanged). LIMIT: nothing ruled says what a DONE_CHECK does while that escalation is open (not held here)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_loops_firm_25_11 import red, saved  # noqa: E402
from test_partial_merge_25_11 import part2, STEPS  # noqa: E402
from xhelpers import H2, XE  # noqa: E402

MERGE2 = {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}
ESC3 = "escalated to Head after 3 attempts: "
RESOLVE3 = {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "the lead named the cause"}


def escalated_part2():
    """A PARTIAL row (1 of 2 merged); its open part had three red runs on one cause (loop 3 escalated), then all its evidence."""
    t = part2()
    for _, step in STEPS[:2]:
        step(t)
    for _ in range(3):
        red(t)
    for _, step in STEPS[2:]:
        step(t)
    return t


def merged_plain():
    """The same row, nothing escalated, part 2 merged live: what a wholly merged row shows."""
    t = part2()
    for _, step in STEPS:
        step(t)
    t.do("Head", dict(MERGE2))
    return t


def old_log(t):
    """The old log: the merge of part 2 stored after the escalation (the door of then let it in); the store is rebuilt from it."""
    con = saved(t)
    con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,'Head','old',ts+60,rulesets,'S5','S6' FROM events ORDER BY seq DESC LIMIT 1", (db.canon(dict(MERGE2)),))
    ledger.rebuild(con, XE)
    return con


def loop3(s):
    return (s.get("loops") or {}).get("3") or {}


class N6(unittest.TestCase):          # PROVISIONAL, ALAN (Wanda 26-11 07:37)
    def test_the_wholly_merged_row_shows_stage_6(self):
        t = escalated_part2()
        self.assertTrue(t.s["blocked_by"].startswith(ESC3), t.s["blocked_by"])          # the escalation is there before the merge
        s = view(XE.decide(t._st, "Head", dict(MERGE2), t.ts + 60, fold=True))
        want = merged_plain().s
        self.assertEqual((s["stage"], s["blocked_by"]), (want["stage"], want["blocked_by"]))
        self.assertEqual(s["stage"], 6)
        self.assertNotIn("escalated", s["blocked_by"] or "")
        self.assertEqual((s["pr"]["state"], len(s["parts"]["merged"])), ("merged", 2))

    def test_the_escalation_stays_on_the_row(self):
        t = escalated_part2()
        s = view(XE.decide(t._st, "Head", dict(MERGE2), t.ts + 60, fold=True))
        self.assertEqual((loop3(s).get("escalated") or {}).get("to"), "Head")
        self.assertEqual((loop3(s)["escalated"]["key"], loop3(s)["escalated"]["at_attempt"]), ("x", 3))

    def test_an_old_log_rebuilds_to_stage_6_and_lists_the_escalation_until_resolved(self):
        t = escalated_part2()
        con = old_log(t)
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["stage"], s["pr"]["state"]), (6, "merged"))
        listed = [(e["ticket"], e["kind"], e["loop_stage"], e["to"]) for e in readapi.escalations(con)]
        self.assertEqual(listed, [("T", "loop", 3, "Head")])
        r = ledger.submit(con, {"ticket": "T", "event": dict(RESOLVE3), "signed_by": "FDE", "order_ref": "z1", "ts": t.ts + 9000}, XE)
        self.assertEqual(r["status"], "accepted", r)
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["stage"], "3" in (s.get("loops") or {})), (6, False))      # resolved, a row above the loop keeps no count of it (settleLoops, core.mjs:225, as for any row that moved on)
        self.assertEqual(readapi.escalations(con), [])
        was = [tuple(x) for x in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(x) for x in con.execute("SELECT * FROM tickets")], was)

    def test_a_later_fact_keeps_stage_6_and_the_escalation(self):
        t = escalated_part2()
        con = old_log(t)
        r = ledger.submit(con, {"ticket": "T", "event": {"kind": "BY_EYE_NOTE", "point": "AP1"}, "signed_by": "Head", "order_ref": "z0", "ts": t.ts + 9000}, XE)
        self.assertEqual(r["status"], "accepted", r)
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["stage"], bool(loop3(s).get("escalated"))), (6, True))


class Unchanged(unittest.TestCase):
    def test_the_live_door_still_refuses_that_merge(self):
        t = escalated_part2()
        why = t.refused("Head", dict(MERGE2))
        self.assertIsNotNone(why)
        self.assertIn(ESC3, why)

    def test_the_partial_row_still_says_the_escalation(self):
        t = escalated_part2()
        self.assertEqual(t.stage, 5)
        self.assertTrue(t.s["blocked_by"].startswith(ESC3), t.s["blocked_by"])


if __name__ == "__main__":
    unittest.main()
