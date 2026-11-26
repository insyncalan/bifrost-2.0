"""ALAN's answer R12 (25-11 12:47, M20968: "yes, build Lang B (PROV stays)"; 08:54, M20349: "Lang B: as Lang's sheet"; PROVISIONAL, rests on M19771, also PROVISIONAL). An old row (a log of code before 05:19) whose scan was given after the PR was
opened and BEFORE its map: the rebuild lists the row and goes on (the one exception to 'a log on missing evidence stops', M19687), and its merge is refused, with the words on the row, until a scan recorded AFTER the map is there; the same for such
a row stored by older code at Ready to merge and opened by this code without a rebuild: at MERGED the order is read from its log.
How: a log is folded on today's rules (the map drops the scan) as far as it folds; where it does not, the map is taken as older code took it (the scan stays, with a mark) and event and row are listed ("scan" in rule_changed). A log that folds without it
shows what today's rules give (X4 b: the row is at 2, listed as a changed stage, and owes the scan anyway).
READINGS: (1) the read given on the old scan does not count after the fresh one: a new read is needed (the safe side), also when the fresh scan is in the old log already. (2) The row stays at the stage its log made; only the merge is refused; a fresh
scan and then a new read cure it. (3) The scan goes with a pure merge of main to the new head: it is still the one from before the map. (4) At MERGED on a stored row with a scan before a map in its log, and a log that does not fold at all: refused, the order
cannot be told. LIMIT: on a row that was not rebuilt the words are in the refusal (and in `rejected`), the read API shows them after the rebuild."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
SCAN, MAP = ("CI", {"kind": "CI_SCAN_GREEN", "head": H1}), ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
PR = ("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
START = (("Head", {"kind": "CREATED", "hash": "v1", "points": list(POINTS), "author_actor": "pm-1"}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}),
         ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"}))
PURE = ("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 100, "pure_merge_of_main": True})
OWED_SCAN, OWED_READ = "a scan after the map is owed", "a new read is owed"


def read(head=H1, actor="reader-1"):
    return ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": actor, "points": list(POINTS)})


def checks(head=H1):
    return tuple(("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in REQ)


def end(head=H1):
    return (("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": head}), ("CI", {"kind": "MERGE_STATE", "state": "clean"}))


EARLY = (*START, PR, SCAN, MAP, *checks(), read(), *end())                                    # ready to merge, on older code
GOOD = (*START, PR, MAP, SCAN, *checks(), read(), *end())


class Old:
    """A file as older code wrote it: the log, the stage it recorded, and the row it stored (it kept the scan when the map came, and no mark of it)."""

    def __init__(self, *events, ticket="T", con=None):
        self.con, self.t, self.st, self.ts, self.n = con if con is not None else db.migrate(db.connect()), ticket, None, 1_700_000_000, 0
        for by, ev in events:
            self.old(by, ev)

    def old(self, by, ev):
        self.ts, self.n = self.ts + 60, self.n + 1
        was = self.st
        self.st = XE.decide(self.st, by, ev, self.ts, fold=True)
        if ev["kind"] == "MAP_DRAFTED" and not view(was)["map"]:                               # (as MAP_DRAFTED stood until 05:19: the scan stays)
            c = view(self.st)
            c["ci_scan"] = view(was)["ci_scan"]
            c["stage"], c["blocked_by"] = XE.derive(self.st)
        self.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,'{}',?,?)",
                         (self.t, db.canon(ev), by, f"{self.t}old{self.n}", self.ts, f"S{view(was)['stage']}" if was else None, f"S{view(self.st)['stage']}"))
        self.con.execute(ledger._UPSERT, ledger.row_for(self.t, self.st))

    def do(self, by, ev):
        self.ts, self.n = self.ts + 60, self.n + 1
        r = ledger.submit(self.con, {"ticket": self.t, "event": ev, "signed_by": by, "order_ref": f"{self.t}new{self.n}", "ts": self.ts}, XE)
        return None if r["status"] == "accepted" else r["reason"]

    def rebuild(self):
        ledger.rebuild(self.con, XE)
        return self

    @property
    def s(self):
        return view(ledger.load_state(self.con, self.t))

    @property
    def listed(self):
        return [x for x in self.s.get("rule_changed") or [] if x["what"] == "scan"]

    def seq(self, kind, n=0):
        return [r[0] for r in self.con.execute("SELECT seq FROM events WHERE ticket=? AND json_extract(event, '$.kind')=? ORDER BY seq", (self.t, kind))][n]

    def same(self):
        was = rows(self.con)
        self.rebuild()
        return rows(self.con) == was


class Rebuilt(unittest.TestCase):
    def test_it_is_listed_and_the_rest_is_rebuilt(self):
        t = Old(*EARLY)
        self.assertIsNone(t.s["blocked_by"])                                                  # as older code showed it: nothing left to wait for
        Old(*GOOD, ticket="U", con=t.con)
        t.rebuild()
        self.assertEqual((t.s["stage"], ledger.load_state(t.con, "T")["status"], [x["seq"] for x in t.listed]), (5, "active", [t.seq("MAP_DRAFTED")]))
        self.assertIn("after the map", t.listed[0]["text"])
        self.assertIn(OWED_SCAN, t.s["blocked_by"])
        self.assertIn(OWED_SCAN, readapi.ticket(t.con, "T")["blocked_by"])
        self.assertEqual([r["ticket"] for r in readapi.rule_changed(t.con)], ["T"])
        self.assertEqual(readapi.ticket(t.con, "U")["blocked_by"], None)
        self.assertTrue(t.same())

    def test_the_merge_is_refused_until_a_scan_after_the_map_and_a_new_read(self):
        t = Old(*EARLY).rebuild()
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2}))                   # of another head: none
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do(*read(actor="reader-7")))                                      # a read on the old scan is one too
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do(*SCAN))
        self.assertIn(OWED_READ, t.s["blocked_by"])
        self.assertIn(OWED_READ, t.do("Head", dict(MERGE)))
        self.assertEqual(t.s["stage"], 5)
        self.assertTrue(t.same())
        self.assertIsNone(t.do(*read(actor="reader-8")))
        self.assertIsNone(t.s["blocked_by"])
        self.assertIsNone(t.do("Head", dict(MERGE)))
        self.assertEqual((t.s["stage"], len(t.listed)), (6, 1))                               # what it was stays listed
        self.assertTrue(t.same())

    def test_a_changes_read_on_the_old_scan_too(self):
        t = Old(*EARLY, ("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]})).rebuild()
        self.assertEqual((t.s["stage"], len(t.listed)), (4, 1))
        self.assertTrue(t.same())

    def test_a_row_merged_on_it_stands_and_is_listed(self):
        t = Old(*EARLY, ("Head", dict(MERGE)), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True})).rebuild()
        self.assertEqual((t.s["stage"], t.s["blocked_by"], len(t.listed)), (7, None, 1))
        t = Old(*EARLY, ("Head", dict(MERGE))).rebuild()
        self.assertEqual((t.s["stage"], len(t.listed)), (6, 1))
        self.assertIsNone(t.do("CI", {"kind": "PR_REVERTED"}))                                # open again: not merged again on it
        self.assertIsNone(t.do(*read(actor="r9")))
        self.assertIsNone(t.do(*end()[1]))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)) or "")
        self.assertTrue(t.same())

    def test_the_scan_that_went_with_a_pure_merge_of_main(self):
        t = Old(*EARLY, PURE).rebuild()
        self.assertEqual((t.s["stage"], t.s["ci_scan"]["head"], t.s["ci_scan"]["carried_from"]), (5, H2, H1))
        m = dict(MERGE, head=H2)
        self.assertIn(OWED_SCAN, t.do("Head", m))
        self.assertIsNone(t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2}))
        self.assertIn(OWED_READ, t.do("Head", m))
        self.assertIsNone(t.do("CI", dict(PURE[1], head="c" * 40)))                            # and the read that goes with the next one
        self.assertIn(OWED_READ, t.do("Head", dict(MERGE, head="c" * 40)))
        self.assertIsNone(t.do(*read("c" * 40, "r9")))
        self.assertIsNone(t.do("Head", dict(MERGE, head="c" * 40)))
        self.assertTrue(t.same())

    def test_a_fresh_scan_in_the_old_log_already(self):
        t = Old(*EARLY, SCAN).rebuild()
        self.assertIn(OWED_READ, t.s["blocked_by"])
        self.assertIn(OWED_READ, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do(*read(actor="r9")))
        self.assertIsNone(t.do("Head", dict(MERGE)))
        t = Old(*EARLY, SCAN, read(actor="r9")).rebuild()                                      # and the new read too
        self.assertIsNone(t.s["blocked_by"])
        self.assertIsNone(t.do("Head", dict(MERGE)))
        t = Old(*EARLY, SCAN, ("Head", dict(MERGE))).rebuild()                                 # and merged on the read before it: it stands
        self.assertEqual((t.s["stage"], len(t.listed)), (6, 1))

    def test_the_usual_order_and_the_same_map_again_are_not_listed(self):
        for events in (GOOD, (*GOOD, MAP), (*START, PR, SCAN, MAP, SCAN, *checks(), read(), *end())):
            t = Old(*events).rebuild()
            self.assertEqual((t.s["stage"], t.listed, t.s["blocked_by"]), (5, [], None))
            self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_one_with_no_read_is_at_2_as_today_and_owes_the_scan(self):
        t = Old(*START, PR, SCAN, MAP, *checks()).rebuild()
        self.assertEqual((t.s["stage"], [x["what"] for x in t.s["rule_changed"]], t.s["ci_scan"]), (2, ["stage"], None))

    def test_a_log_of_today_is_as_it_was(self):
        t = L(3)
        for by, ev in (("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), MAP):
            self.assertIsNone(t.do(by, ev))
        self.assertEqual((t.s["stage"], t.s["ci_scan"]), (2, None))
        self.assertTrue(t.rebuilt_equal())
        self.assertIn("rule_changed" in t.s and t.s["rule_changed"] or [], ([],))

    def test_nobody_types_it(self):
        t = Old(*START, PR, SCAN)
        self.assertIsNone(t.do("FDE", dict(MAP[1], kept_scan="ledger")))
        self.assertIsNone(t.s["ci_scan"])
        self.assertNotIn("kept_scan", t.con.execute("SELECT event FROM events ORDER BY seq DESC LIMIT 1").fetchone()[0])
        self.assertIsNone(XE.decide(Old(*START, PR, SCAN).st, "FDE", dict(MAP[1], kept_scan="ledger"), 1_800_000_000)["context"]["ci_scan"])      # the machine asked alone, at the door

    def test_the_next_pr_in_the_usual_order_is_free(self):
        t = Old(*EARLY, ("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), MAP, ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), *checks(H2), read(H2), *end(H2)).rebuild()
        self.assertEqual((t.s["blocked_by"], [x["seq"] for x in t.listed]), (None, [t.seq("MAP_DRAFTED")]))
        self.assertIsNone(t.do("Head", dict(MERGE, head=H2)))

    def test_only_the_map_it_takes_is_listed(self):
        first = (*START, PR, SCAN, MAP, SCAN, *checks(), read(), *end())                       # folds on today's rules
        second = (("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), MAP, *checks(H2), read(H2), *end(H2))
        t = Old(*first, *second).rebuild()
        self.assertEqual([x["seq"] for x in t.listed], [t.seq("MAP_DRAFTED", 1)])
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE, head=H2)))
        t = Old(*EARLY, *second).rebuild()                                                     # both
        self.assertEqual([x["seq"] for x in t.listed], [t.seq("MAP_DRAFTED", 0), t.seq("MAP_DRAFTED", 1)])

    def test_the_same_map_again_is_not_listed(self):
        t = Old(*START, PR, SCAN, SCAN, MAP, MAP, *checks(), read(), *end()).rebuild()
        self.assertEqual([x["seq"] for x in t.listed], [t.seq("MAP_DRAFTED", 0)])

    def test_the_open_part_of_a_partial_row(self):
        part2 = (("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), MAP, *checks(H2), read(H2), *end(H2))
        t = Old(*START, ("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T-n"}), *EARLY[4:], ("Head", dict(MERGE)), *part2).rebuild()
        self.assertEqual((t.s["stage"], len(t.listed), OWED_SCAN in t.s["blocked_by"]), (5, 2, True))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE, head=H2)))
        self.assertIsNone(t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2}))
        self.assertIsNone(t.do(*read(H2, "r9")))
        self.assertIsNone(t.do("Head", dict(MERGE, head=H2)))
        self.assertTrue(t.same())

    def test_a_held_and_a_closed_row(self):
        t = Old(*EARLY, ("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"})).rebuild()
        self.assertEqual(len(t.listed), 1)
        self.assertIsNone(t.do("Head", {"kind": "CLEAR_HOLD", "reason": "y"}))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))
        t = Old(*EARLY, ("Head", dict(CLOSE))).rebuild()
        self.assertEqual((len(t.listed), t.s["closed"]["kind"]), (1, "withdrawn"))
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))

    def test_with_other_things_that_the_merge_waits_for(self):
        t = Old(*EARLY, ("CI", {"kind": "NAMED_TEST_FLAKY", "test": "t", "point": "AP1"})).rebuild()
        self.assertIn(OWED_SCAN, t.s["blocked_by"])
        self.assertIn("flaky", t.s["blocked_by"])

    def test_a_late_revert_alone_keeps_no_scan(self):
        t = Old(*START, PR, SCAN, MAP, SCAN, *checks(), read(), *end(), ("Head", dict(MERGE)))      # the early scan was given again: nothing rests on it
        for by, ev in (("Head", dict(CLOSE)), ("CI", {"kind": "PR_REVERTED"}), ("Head", {"kind": "REOPEN"}), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})):
            t.ts, t.n = t.ts + 60, t.n + 1
            t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES ('T',?,?,?,?,'{}','S6','S6')", (db.canon(ev), by, f"late{t.n}", t.ts))
        self.assertEqual([x["what"] for x in t.rebuild().s["rule_changed"]], ["stage", "late"])              # (the steps between the two scans, X4 b)

    def test_a_late_revert_that_landed_stays_landed(self):
        t = Old(*START, PR, MAP, SCAN, *checks(), read(), *end(), ("Head", dict(MERGE)))
        for by, ev in (("Head", dict(CLOSE)), ("CI", {"kind": "PR_REVERTED"}), ("Head", {"kind": "REOPEN"}), ("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), MAP, *checks(H2), read(H2), *end(H2)):
            t.old(by, ev)
        t.rebuild()
        self.assertEqual((t.s["stage"], [x["what"] for x in t.s["rule_changed"]], t.s["merged"]), (5, ["scan"], None))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE, head=H2)))

    def test_with_a_late_revert_that_older_code_did_not_land(self):
        late = (("Head", dict(CLOSE)), ("CI", {"kind": "PR_REVERTED"}), ("Head", {"kind": "REOPEN"}), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}))
        t = Old(*EARLY, ("Head", dict(MERGE)))
        for by, ev in late:                                                                    # (what older code made of them is not the row's matter here)
            t.ts, t.n = t.ts + 60, t.n + 1
            t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES ('T',?,?,?,?,'{}','S6','S6')", (db.canon(ev), by, f"late{t.n}", t.ts))
        t.rebuild()
        self.assertEqual((sorted(x["what"] for x in t.s["rule_changed"]), bool(t.s["done"])), (["late", "scan"], True))
        self.assertTrue(t.same())
        st = ledger.load_state(t.con, "T")
        self.assertEqual(view(ledger.fold_ticket(t.con, "T", XE))["done"], view(st)["done"])

    def test_what_does_not_fold_that_way_either_stops_the_ticket_at_its_own_place(self):
        t = Old(*EARLY)
        bad = t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts) VALUES ('T',?,'Head','bad',1900000000)", (db.canon(dict(MERGE, head=H2)),)).lastrowid
        was = rows(t.con)[0]
        t.rebuild()
        self.assertEqual(stopped(self, t.con, was)["seq"], bad)
        t = Old(*START, PR, MAP, *checks())                                                    # no scan at all: missing evidence (M19687)
        bad = t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts) VALUES ('T',?,'FDE','bad',1900000000)", (db.canon(read()[1]),)).lastrowid
        was = rows(t.con)[0]
        t.rebuild()
        self.assertEqual(stopped(self, t.con, was)["seq"], bad)

    def test_a_row_frozen_by_older_code(self):
        t = Old(*EARLY)
        t.con.execute("UPDATE tickets SET snapshot=?", (json.dumps(dict(ledger.load_state(t.con, "T"), status="error", error={"message": "x"})),))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))


class Stored(unittest.TestCase):
    """Opened by this code without a rebuild."""

    def test_its_merge_is_refused_and_the_words_are_said(self):
        t = Old(*EARLY)
        was = rows(t.con)
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))
        self.assertIn(OWED_SCAN, t.con.execute("SELECT reason FROM rejected").fetchone()[0])
        self.assertEqual(rows(t.con), was)

    def test_a_scan_after_the_map_and_a_new_read_free_it(self):
        t = Old(*EARLY)
        self.assertIsNone(t.do(*read(actor="reader-7")))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do(*SCAN))
        self.assertIn(OWED_READ, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do(*read(actor="reader-8")))
        self.assertIsNone(t.do("Head", dict(MERGE)))
        live = t.s
        t.rebuild()
        self.assertEqual({k: v for k, v in t.s.items() if k != "rule_changed"}, live)
        self.assertEqual(len(t.listed), 1)

    def test_the_scan_that_went_with_a_pure_merge_of_main_before_or_now(self):
        t = Old(*EARLY, PURE)
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE, head=H2)))
        t = Old(*EARLY)
        self.assertIsNone(t.do(*PURE))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE, head=H2)))

    def test_a_fresh_scan_in_the_old_log_already(self):
        t = Old(*EARLY, SCAN)
        self.assertIn(OWED_READ, t.do("Head", dict(MERGE)))
        self.assertIsNone(t.do(*read(actor="r9")))
        self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_one_read_by_this_code_on_the_old_scan(self):
        t = Old(*START, PR, SCAN, MAP, *checks())
        for by, ev in (read(), *end()):
            self.assertIsNone(t.do(by, ev))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE)))

    def test_the_usual_order_merges(self):
        for events in (GOOD, (*GOOD, MAP), (*START, PR, SCAN, MAP, SCAN, *checks(), read(), *end())):
            t = Old(*events)
            self.assertIsNone(t.do("Head", dict(MERGE)))
        t = Old(*EARLY, ("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), MAP, ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), *checks(H2), read(H2), *end(H2))
        self.assertIsNone(t.do("Head", dict(MERGE, head=H2)))

    def test_a_row_that_is_not_there(self):
        t = Old(*EARLY)
        t.con.execute("DELETE FROM tickets")
        self.assertIn("does not exist", t.do("Head", dict(MERGE)))

    def test_a_log_that_does_not_fold_cannot_tell(self):
        t = Old(*EARLY)
        t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts) VALUES ('T',?,'Head','bad',1800000000)", (db.canon(dict(MERGE, head=H2)),))
        got = t.do("Head", dict(MERGE))
        self.assertIn("cannot be told", got)
        self.assertIn("seq", got)


class Rule(unittest.TestCase):
    """The rule under it (M19772), two mutants of Banner's read (incoming/Banner-bifrost2-r12-25-11.md) pinned: it is asked at every stage, and in a replay too."""

    def test_at_stage_5_the_open_part_of_a_partial_row(self):
        t = L(2)
        for by, ev in (("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T-n"}), PR, MAP, SCAN, *checks(), read(), *end(), ("Head", dict(MERGE)), ("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H2})):
            self.assertIsNone(t.do(by, ev), ev)
        self.assertEqual((t.s["stage"], bool(t.s["ci_scan"]), t.s["map"]), (5, True, None))
        self.assertIsNone(t.do(*MAP))
        self.assertEqual((t.s["stage"], t.s["ci_scan"]), (5, None))
        self.assertIn("ci_scan", t.do(*read(H2)))
        self.assertTrue(t.rebuilt_equal())

    def test_in_a_replay_of_a_log_of_today(self):
        t = L(2)
        for by, ev in (PR, SCAN, MAP, *checks()):
            self.assertIsNone(t.do(by, ev))
        self.assertEqual((t.s["stage"], t.s["ci_scan"]), (2, None))
        self.assertTrue(t.rebuilt_equal())
        self.assertIsNone(t.s.get("rule_changed"))
        for by, ev in (SCAN, read(), *end()):
            self.assertIsNone(t.do(by, ev))
        self.assertTrue(t.rebuilt_equal())
        self.assertIsNone(t.do("Head", dict(MERGE)))
        self.assertTrue(t.rebuilt_equal())

    def test_a_scan_before_the_pr_is_no_such_row(self):
        """The PR takes it away, on older code too (8465178, 7a83c55, 0083983 refused the read): such a log is missing evidence (M19687), that ticket stops (R2)."""
        t = Old(*START, SCAN, PR, MAP, *checks())
        self.assertIsNone(t.s["ci_scan"])
        bad = t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts) VALUES ('T',?,'FDE','bad',1900000000)", (db.canon(read()[1]),)).lastrowid
        was = rows(t.con)[0]
        t.rebuild()
        self.assertEqual(stopped(self, t.con, was)["seq"], bad)

    def test_a_scan_of_a_head_to_come_before_the_map_and_a_pure_merge_to_it(self):
        t = Old(*START, PR, ("CI", {"kind": "CI_SCAN_GREEN", "head": H2}), MAP, PURE, *checks(H2), read(H2), *end(H2)).rebuild()
        self.assertEqual((t.s["stage"], len(t.listed)), (5, 1))
        self.assertIn(OWED_SCAN, t.do("Head", dict(MERGE, head=H2)))


if __name__ == "__main__":
    unittest.main()
