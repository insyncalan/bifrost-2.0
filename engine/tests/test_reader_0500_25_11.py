"""25-11 05:0x: a second reader's findings on 7a83c55 (1 to 10 and two old ones; 11, a second revert with no PR, stays refused: the same one told twice must not take out another part) and the SQL half of D4 (Lang's list 9). List 9 nos. 1, 2 (ruling 11, ALAN, M19748) and 8 (M19757) were built and taken out. Each red first on the tree before.
Q20's reading: a withdrawn done-check takes an imported release back until a NEW passed tag check. LIMIT: what an imported row's withdrawal means is a reading of Q20, not a ruling of its own."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, scheduler  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

H = 3600
HOLD = {"kind": "SET_HOLD", "why": "waits", "release_condition": "x"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "r"}
PURE = {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True}
ZERO = {"kind": "BUILD_LOG", "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


def merged(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40}) is None


def evidence(t, head, reader="r9"):
    for by, ev in [("CI", {"kind": "CI_SCAN_GREEN", "head": head})] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")] + [
            ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.refused(by, ev)


def imported(stage, **over):
    con = db.migrate(db.connect())
    importer.import_rows(con, [dict({"row": 9, "stage": stage, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5}, **over)], "f.json", 1_700_000_000, XE)
    return con


def send(con, by, ev, n):
    return ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{n}", "ts": 1_700_000_100 + n * 60}, XE)


def stage(con):
    return con.execute("SELECT stage FROM tickets").fetchone()[0]


class ImportedRelease(unittest.TestCase):
    VOIDS = (("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1"]}), ("Head", {"kind": "SCOPE_CHANGE"}), ("FDE", {"kind": "POINT_MARKED_PROPOSAL"}), ("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"}),
             ("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"}), ("CI", {"kind": "POINTS_VERSION_CHANGED"}), ("CI", {"kind": "PART_FOLLOWUP_MISSING"}))

    def released(self):
        con = imported(7)
        send(con, "CI", {"kind": "TAG_OBSERVED", "name": "v1.3.3"}, 1)
        send(con, "Head", {"kind": "TAG_CHECK", "passed": True}, 2)
        self.assertEqual(stage(con), 7)
        return con

    def test_1_a_withdrawn_row_is_not_released_by_a_void(self):
        for by, ev in self.VOIDS:
            con = self.released()
            self.assertEqual(send(con, "Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"}, 3)["status"], "accepted")
            self.assertEqual(stage(con), 6)
            send(con, by, ev, 4)
            self.assertEqual(stage(con), 6, ev)

    def test_1_only_a_new_tag_and_its_check_after_the_withdrawal_release_it(self):
        """The Head 25-11 05:52 (M19826, PROVISIONAL): not the same tag's check, not a done-check of "". [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R7: 'keep' (its question: 'a withdrawal ends only by a new exact tag CI observed AND its check (PROV...)') (lang-alan-questions-25-11-v2.md:11, :30); Lang stale-labels-6a3ee89]"""
        con = self.released()
        send(con, "Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"}, 3)
        for n, (by, ev) in enumerate((("Head", {"kind": "TAG_CHECK", "passed": True}), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.3"}), ("Head", {"kind": "TAG_CHECK", "passed": True}), ("Product Manager", {"kind": "DONE_CHECK", "head8": ""}))):
            send(con, by, ev, 4 + n)
            self.assertEqual(stage(con), 6, ev)
        send(con, "CI", {"kind": "TAG_OBSERVED", "name": "v1.3.4"}, 9)
        self.assertEqual(stage(con), 6)
        send(con, "Head", {"kind": "TAG_CHECK", "passed": True}, 10)
        self.assertEqual(stage(con), 7)

    def test_1_a_withdrawal_stored_by_0083983_or_2cd7a68_still_stands(self):
        con = self.released()
        st = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        st["context"]["merged"]["withdrawn"] = True
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(st),))
        send(con, "Head", {"kind": "BY_EYE_NOTE", "point": "AP1"}, 3)
        self.assertEqual(stage(con), 6)

    def test_1_a_second_import_does_not_end_the_withdrawal(self):
        con = imported(8, tagged=True)
        send(con, "Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"}, 1)
        self.assertEqual(stage(con), 6)
        importer.import_rows(con, [{"row": 9, "stage": 8, "title": "other", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5, "tagged": True}], "g.json", 1_700_009_000, XE, append=True)
        self.assertEqual(stage(con), 6)
        was = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], was)

    def test_2_a_second_import_does_not_bring_the_label_back(self):
        con = imported(8, tagged=True)
        send(con, "Head", {"kind": "TAG_CHECK", "passed": True}, 1)
        send(con, "Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"}, 2)
        importer.import_rows(con, [{"row": 9, "stage": 8, "title": "t", "owner": "banner", "release": "1.3.3", "src": "x", "pr": 5, "tagged": True}], "g.json", 1_700_009_000, XE, append=True)
        r = con.execute("SELECT stage, blocked_by FROM tickets").fetchone()
        self.assertTrue(r["stage"] == 6 or "withheld" in (r["blocked_by"] or ""), tuple(r))

    def test_a_wrong_tag_on_an_imported_released_row_is_said_and_stays_said(self):
        con = imported(8, tagged=True)
        send(con, "CI", {"kind": "WRONG_TAG"}, 1)
        send(con, "FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1"]}, 2)
        send(con, "Head", {"kind": "TAG_CHECK", "passed": True}, 3)
        self.assertIn("wrong", con.execute("SELECT blocked_by FROM tickets").fetchone()[0] or "")


class Evidence(unittest.TestCase):
    def test_3_a_reader_who_becomes_the_builder_in_other_letters(self):
        for name in ("R9", "r9 ", " R9"):
            t = XT(4)
            evidence(t, H1)
            self.assertEqual(t.stage, 5)
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": name, "points_hash": t.s["body_hash"]})
            self.assertEqual((t.s["read"], merged(t, H1)), (None, False), name)
        t = XT(0)
        for who in ("PM-1", "pm-1 "):
            self.assertIsNotNone(t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": who, "lint_ok": True}), who)

    def test_4_and_5_an_early_merge_state_is_kept_for_its_own_head_short_or_long(self):
        for told in (H2, H2[:8]):
            for other in ("clean", "dirty"):
                t = XT(6)
                t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": told})
                t.do("CI", {"kind": "MERGE_STATE", "state": other, "head": H3})
                t.do("CI", dict(PURE))
                self.assertFalse(merged(t, H2), (told, other))
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2[:8]})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "head": H2})
        t.do("CI", dict(PURE))
        self.assertTrue(merged(t, H2))

    def test_6_a_red_of_a_head_that_comes_back_counts(self):
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "identical_patch": True})
        evidence(t, H2)
        self.assertEqual(t.stage, 5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "identical_patch": True})
        self.assertFalse(merged(t, H1))
        self.assertEqual(sum(t.s["loops"].get("3", {"attempts": {}})["attempts"].values()), 0)      # one run, counted once (the row reached 4 in between: a fresh count, and this red is not a new run)

    def test_6_a_green_after_the_red_of_that_head_ends_it(self):
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "identical_patch": True})
        evidence(t, H2)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "identical_patch": True})
        self.assertTrue(merged(t, H1))

    def test_a_size_of_nothing_keeps_the_size(self):
        t = XT(3)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 900})
        t.refused("CI", {"kind": "NEW_COMMIT", "head": H3, "size": None})
        self.assertEqual(t.s["pr"]["size"], 900)
        for v in ("9", -1, 1.5, True):
            self.assertIsNotNone(XT(3).refused("CI", {"kind": "NEW_COMMIT", "head": H2, "size": v}), v)


class Held(unittest.TestCase):
    def test_7_a_fact_taken_under_a_hold_is_counted(self):
        t = XT(3)
        t.do("Head", HOLD)
        t.green(H1)
        for n in (1, 2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"r{n}", "points": ["AP1"]})
        self.assertEqual((t.stage, t.s["loops"]["4"]["escalated"]["to"]), (3, "wanda"))
        t.do("Head", CLEAR)
        self.assertEqual((t.stage, t.s["loops"]["4"]["escalated"]["to"]), (4, "wanda"))
        t = XT(4)
        t.do("Head", HOLD)
        evidence(t, H1)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("Head", CLEAR)
        self.assertEqual((t.stage, t.s["loops"]["5"]["escalated"]["to"]), (5, "Head"))

    def test_8_a_pin_and_the_clock_s_events_see_the_stage_that_is_shown(self):
        t = XT(2)
        t.do("Head", HOLD)
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.do("Head", {"kind": "PIN", "reason": "k", "expires": t.ts + 9999})
        self.assertEqual((t.stage, t.s["pinned"]["stage"]), (2, 2))
        self.assertIsNone(t.refused("CI", dict(ZERO)))
        self.assertIsNone(t.refused("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "stage": 2}))

    def test_9_a_row_stored_by_6966e1d_reads_the_same(self):
        t = XT(4)
        t.do("Head", HOLD)
        t._st["context"]["held"]["stage"], t._st["context"]["hold_stage"] = 3, None
        t.do("Head", {"kind": "BY_EYE_NOTE", "point": "AP1"})
        self.assertEqual(t.stage, 3)
        t = XT(6)
        t._st["context"]["early_checks"] = {REQ[0]: {"head": H2, "result": "red"}}
        t.do("CI", dict(PURE))
        self.assertFalse(merged(t, H2))


class Logs(unittest.TestCase):
    def at(self, t, s, by, ev):
        t.ts = self.e + int(s * H) - 60
        return t.refused(by, ev)

    def test_10_a_look_with_no_words_or_wrong_fields_is_not_checked(self):
        good = {k: v for k, v in ZERO.items() if k != "kind"}
        for bad in ({"taken": False, "reason": ""}, {"taken": False, "reason": "  "}, dict(good, commits_since_last="0"), {k: v for k, v in good.items() if k != "tests_run"}, dict(good, branch_exists=1), dict(good, pr_number=0), dict(good, branch_ts="x")):
            ev = scheduler.look_event(lambda _t: bad, "T")
            self.assertEqual((ev["taken"], bool(ev["reason"].strip())), (False, True), bad)
        self.assertNotEqual(scheduler.look_event(lambda _t: dict(good), "T").get("taken"), False)


class Sql(unittest.TestCase):
    def test_d4_there_is_no_id_8_in_the_store(self):
        t = XT(8)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        for _ in range(2):
            for v in (8, -3, "x", 2.5):
                with self.assertRaises(sqlite3.Error):
                    con.execute("UPDATE tickets SET stage=?", (v,))
            for st in ("S8", "S-1", "x"):
                with self.assertRaises(sqlite3.Error):
                    con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,event,signed_by,'z'||?,ts,rulesets,'S1',? FROM events LIMIT 1", (st, st))
            ledger.rebuild(con, XE)                                                          # the table is made again: the rule must still stand
        con.execute("UPDATE tickets SET stage=3")
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
