"""26-11, N6 ruling A (Wanda 26-11 08:30, WO-M22786, box owner), verbatim: "N6 ruling: A, for a MERGED PR only: the void lines of REQUIRED_CHECK_RED/SKIPPED and MERGEABLE_NOT_CLEAN
do not clear its read or merge_state (machine.mjs:140); the fact is still filed and the loop still counted; open and closed-unmerged PRs unchanged; test_of_a_merged_pr_they_take_nothing
stays unchanged; add one test per fact." One test per fact on a merged PR, live and in a fold (an old log rebuilt; a rebuild gives the same rows): read and merge_state kept, the fact
filed (accepted, in the ledger, its voids counted in flags.voids as before), the loops as they were counted (no loop of today's gate files counts these three kinds, so the count
is unchanged; on the N6 old log loop 3 stays escalated). Controls: an open PR and a closed-unmerged PR as before. LIMIT: checks and pt_ok of a merged PR are still cleared by the
red/skipped lines (the ruling names read and merge_state only)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_loops_firm_25_11 import red, saved  # noqa: E402
from test_partial_merge_25_11 import part2, STEPS  # noqa: E402
from xhelpers import H2, XE, XT  # noqa: E402

RED, SKIPPED, DIRTY = "REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED", "MERGEABLE_NOT_CLEAN"
VOIDS = {RED: 2, SKIPPED: 2, DIRTY: 1}                                       # the void lines each one hits (PT_MAP_CI and MERGE_ARGOS for red/skipped; MERGE_ARGOS for not clean), as on 6a3ee89
KEPT = ("merged", "clean", "APPROVE")


def kept(s):
    return (s["pr"]["state"], s["merge_state"], (s["read"] or {}).get("verdict"))


def rows(con):
    return [tuple(x) for x in con.execute("SELECT * FROM tickets")]


def facts(con, kind):
    return [json.loads(e)["kind"] for (e,) in con.execute("SELECT event FROM events")].count(kind)


def n6_old_log():
    """The N6 old log (as test_gaps_old_25_11 test_of_a_merged_pr_they_take_nothing): part 2 merged while loop 3 of the open part was escalated; the store rebuilt from it."""
    t = part2()
    for _, step in STEPS[:2]:
        step(t)
    for _ in range(3):
        red(t)
    for _, step in STEPS[2:]:
        step(t)
    con = saved(t)
    con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,'Head','old',ts+60,rulesets,'S5','S6' FROM events ORDER BY seq DESC LIMIT 1",
                (db.canon({"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}),))
    ledger.rebuild(con, XE)
    return t, con


class MergedPR(unittest.TestCase):             # ruling A, Wanda 26-11 08:30 (WO-M22786)
    def one(self, kind):
        # live: a merged row (stage 6) is told the fact
        t = XT(7)
        before = t.s
        self.assertEqual(kept(before), KEPT)
        t.do("CI", {"kind": kind})
        s = t.s
        self.assertEqual(kept(s), KEPT, kind)
        self.assertEqual((s["stage"], s["read"], s["merge_state"]), (6, before["read"], before["merge_state"]), kind)
        self.assertEqual((s["version_events"], s["flags"].get("voids", 0)), (before["version_events"] + 1, before["flags"].get("voids", 0) + VOIDS[kind]), kind)      # filed and its voids counted
        self.assertEqual(s["loops"], before["loops"], kind)                     # the loops as counted (none counts this kind)
        # fold: the same log stored and rebuilt
        con = saved(t)
        self.assertEqual(facts(con, kind), 1)
        f = view(ledger.load_state(con, "T"))
        self.assertEqual((kept(f), f["read"], f["flags"].get("voids", 0), f["loops"]), (KEPT, s["read"], s["flags"].get("voids", 0), s["loops"]), kind)
        was = rows(con)
        ledger.rebuild(con, XE)
        self.assertEqual(rows(con), was, kind)
        # the N6 old log: the wholly merged row at 6, loop 3 escalated; the fact told after the fold
        o, con = n6_old_log()
        b = view(ledger.load_state(con, "T"))
        self.assertEqual((b["stage"], kept(b), bool(b["loops"]["3"]["escalated"])), (6, KEPT, True))
        r = ledger.submit(con, {"ticket": "T", "event": {"kind": kind}, "signed_by": "CI", "order_ref": "z1", "ts": o.ts + 9000}, XE)
        self.assertEqual(r["status"], "accepted", r)
        self.assertEqual(facts(con, kind), 1)
        a = view(ledger.load_state(con, "T"))
        self.assertEqual((a["stage"], kept(a), a["read"]), (6, KEPT, b["read"]), kind)
        self.assertEqual((a["flags"].get("voids", 0), a["loops"]), (b["flags"].get("voids", 0) + VOIDS[kind], b["loops"]), kind)
        self.assertTrue(a["loops"]["3"]["escalated"], kind)
        was = rows(con)
        ledger.rebuild(con, XE)
        self.assertEqual(rows(con), was, kind)

    def test_required_check_red_keeps_the_read_and_merge_state_of_a_merged_pr(self):
        self.one(RED)

    def test_required_check_skipped_keeps_the_read_and_merge_state_of_a_merged_pr(self):
        self.one(SKIPPED)

    def test_mergeable_not_clean_keeps_the_read_and_merge_state_of_a_merged_pr(self):
        self.one(DIRTY)


class Unchanged(unittest.TestCase):            # open and closed-unmerged PRs as before (6a3ee89)
    def test_an_open_pr_is_cleared_as_before(self):
        for kind, to in ((RED, 3), (SKIPPED, 3), (DIRTY, 4)):
            t = XT(6)
            before = t.s
            self.assertEqual((before["stage"], before["pr"]["state"], before["merge_state"], before["read"]["verdict"]), (5, "open", "clean", "APPROVE"))
            t.do("CI", {"kind": kind})
            s = t.s
            self.assertEqual((s["stage"], s["read"], s["merge_state"], s["flags"].get("voids", 0)), (to, None, None, VOIDS[kind]), kind)
            con = saved(t)
            f = view(ledger.load_state(con, "T"))
            self.assertEqual((f["stage"], f["read"], f["merge_state"]), (to, None, None), kind)
            was = rows(con)
            ledger.rebuild(con, XE)
            self.assertEqual(rows(con), was, kind)

    def test_a_closed_unmerged_pr_is_as_before(self):
        for kind in (RED, SKIPPED, DIRTY):
            t = XT(6)
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            before = t.s
            self.assertEqual(before["pr"]["state"], "closed")
            t.do("CI", {"kind": kind})
            s = t.s
            drop = lambda x: {k: v for k, v in x.items() if k not in ("last_ts", "version_events")}      # noqa: E731
            self.assertEqual(drop(s), drop(before), kind)                         # as on 6a3ee89: only the count of events and the last time move
            self.assertEqual(s["version_events"], before["version_events"] + 1, kind)
            con = saved(t)
            self.assertEqual(drop(view(ledger.load_state(con, "T"))), drop(before), kind)
            was = rows(con)
            ledger.rebuild(con, XE)
            self.assertEqual(rows(con), was, kind)


if __name__ == "__main__":
    unittest.main()
