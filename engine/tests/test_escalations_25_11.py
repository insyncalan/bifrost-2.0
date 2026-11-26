"""Wanda's ruling 25-11 00:35 (WO-M18754): stages 0 and 4 escalate to Wanda; 2, 3, 5 and 6 to the Head first; every escalation is also visible to Wanda; the role "wanda" (Specialist).
LIMIT: "visible" is the record and GET /api/escalations; no message is sent. When an unsolved Head escalation goes on to Wanda (and after how long) is not ruled."""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, roles  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402


def load(con, ticket, t):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


def row_at(stage):
    """A row with the loop of `stage` escalated."""
    if stage == 0:
        t = XT()
        for _ in (1, 2):
            t.do("FDE", {"kind": "REVIEW_CHANGES"})
    elif stage == 2:
        t = XT(2)
        for _ in (1, 2):
            t.ts += 2 * 3600                                                 # RR:133, Q13: the machine takes a chase at 2 h and the next 2 h later
            t.do("Scheduler", {"kind": "CHASE"})
    elif stage == 4:
        t = XT(4)
        for n in (1, 2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{n}", "points": ["AP1"]})
    elif stage == 5:
        t = XT(6)
        for _ in (1, 2):
            t.do("Head", {"kind": "MERGE_REFUSED"})
    else:
        t = XT(7)
        t.do("CI", {"kind": "SHARD_FAILED"})
    return t


class TheRole(unittest.TestCase):
    def test_the_word_is_a_role_the_name_is_not_and_the_database_agrees(self):
        self.assertTrue(roles.is_role("wanda"))
        for n in ("Wanda", "WANDA", " wanda", "Specialist"):
            self.assertFalse(roles.is_role(n), n)
        con = db.migrate(db.connect())
        db.append_event(con, "T1", {"kind": "X"}, "wanda", "o1", 1)
        with self.assertRaises(sqlite3.IntegrityError):
            db.append_event(con, "T1", {"kind": "X"}, "Wanda", "o2", 1)

    def test_wanda_signs_the_resolution_and_nothing_that_moves_a_row(self):
        for step, ev in ((1, {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "v1"}), (4, {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}),
                         (6, {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), (3, {"kind": "PIN", "reason": "r"}), (3, {"kind": "SET_HOLD", "why": "x", "release_condition": "y"}), (3, {"kind": "PR_CLOSED_UNMERGED"})):
            t = XT(step)
            before = dict(t.s)
            why = t.refused("wanda", ev)
            self.assertTrue(why and ("may be signed" in why or "not signed by the Head" in why), (ev["kind"], why))      # the assignment is refused in the ruleset's own words
            self.assertEqual(dict(t.s), before, ev["kind"])


class WhoActs(unittest.TestCase):
    def test_the_target_and_the_resolver_of_every_stage_that_has_a_cap(self):
        for stage, to, wrong in ((0, "wanda", "Head"), (4, "wanda", "Product Manager"), (2, "Head", "wanda"), (5, "Head", "wanda"), (6, "Head", "wanda")):
            t = row_at(stage)
            e = t.s["loops"][str(stage)]["escalated"]
            self.assertEqual((e["to"], e["visible_to"]), (to, ["wanda"]), stage)
            (self.assertIn if stage != 6 else self.assertNotIn)(f"escalated to {to}", t.s["blocked_by"])      # 6 escalates and holds nothing (ruling 7, 25-11)
            self.assertIn("only", t.refused(wrong, {"kind": "LOOP_RESOLVED", "stage": stage, "reason": "r"}))
            self.assertIsNone(t.refused(to, {"kind": "LOOP_RESOLVED", "stage": stage, "reason": "r"}))
            self.assertIsNone(t.s["loops"][str(stage)]["escalated"])

    def test_the_second_return_from_ready_to_merge_is_the_heads_and_visible_to_wanda(self):
        t = XT(6)
        for head in (H2, "c" * 40):
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
            t.green(head)
            t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
        self.assertEqual((t.s["flags"]["escalated"]["role"], t.s["flags"]["escalated"]["visible_to"]), ("Head", ["wanda"]))


class Visible(unittest.TestCase):
    def test_the_list_has_every_escalation_whoever_owns_it_and_a_resolved_one_leaves_it(self):
        con = db.migrate(db.connect())
        for stage in (0, 2, 4, 5, 6):
            load(con, f"R{stage}", row_at(stage))
        load(con, "Z", XT(4))
        self.assertEqual([(r["ticket"], r["loop_stage"], r["to"], r["visible_to"]) for r in readapi.escalations(con)],
                         [("R0", 0, "wanda", ["wanda"]), ("R2", 2, "Head", ["wanda"]), ("R4", 4, "wanda", ["wanda"]), ("R5", 5, "Head", ["wanda"]), ("R6", 6, "Head", ["wanda"])])
        self.assertTrue(all(r["why"] and r["since_ts"] for r in readapi.escalations(con)))
        self.assertEqual(readapi.route(con, "/api/escalations")[0], 200)
        r = ledger.submit(con, {"ticket": "R4", "event": {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"}, "signed_by": "wanda", "order_ref": "res", "ts": 2_000_000_000}, XE)
        self.assertEqual(r["status"], "accepted", r)
        self.assertNotIn("R4", [x["ticket"] for x in readapi.escalations(con)])

    def test_a_second_return_is_on_the_list(self):
        con = db.migrate(db.connect())
        t = XT(6)
        for head in (H2, "c" * 40):
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
            t.green(head)
            t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
        load(con, "B", t)
        self.assertEqual([(r["kind"], r["to"], r["visible_to"]) for r in readapi.escalations(con)], [("back_to_4_from_5", "Head", ["wanda"])])


if __name__ == "__main__":
    unittest.main()
