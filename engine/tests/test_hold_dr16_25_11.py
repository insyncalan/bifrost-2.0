"""DR16 (firm, 25-11): a hold stops a row advancing, is not cleared by itself, and a void of a held row applies. And Lang ffb45be no. 8: BUILD_NOT_CHECKED is refused once the check can be decided.
READING: 'advancing' is any higher stage, also back up to the stage it was held at after a void; facts are recorded and count at the clear; a merge is an advance, so MERGED is refused while held.
LIMIT: a wait (waiting_on) stops nothing (DR15)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

HOLD = {"kind": "SET_HOLD", "why": "waits for the Human", "release_condition": "their word"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "said"}
MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
H = 3600


def read(t, head=H1):
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})


class Hold(unittest.TestCase):
    def test_facts_are_recorded_and_the_row_stays_until_the_clear(self):
        t = XT(4)
        t.do("Head", HOLD)
        read(t)
        t.green(H1, [*REQ, "Scan"])
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual((t.stage, t.s["read"]["verdict"], "on hold" in t.s["blocked_by"], "waits for the Human" in t.s["blocked_by"]), (4, "APPROVE", True, True))
        t.do("Head", CLEAR)
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))

    def test_no_stage_goes_up_while_held(self):
        for step, by, ev in ((0, "FDE", None), (1, "Head", "BUILDER"), (3, "CI", "GREEN"), (7, "CI", "TAG")):
            t = XT(step)
            at = t.stage
            t.do("Head", {"kind": "HOLD", "reason": "r"})
            if ev is None:
                t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
                t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})
            elif ev == "BUILDER":
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"})
            elif ev == "GREEN":
                t.green(H1)
            else:
                # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
                t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1})
                t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
                t.do("Head", {"kind": "TAG_CHECK", "passed": True})
            self.assertEqual(t.stage, at, step)
            t.do("Head", {"kind": "RESUME", "reason": "r"})
            self.assertEqual(t.stage, at + 1, step)

    def test_a_merge_is_refused_while_held_and_taken_after(self):
        t = XT(6)
        t.do("Head", HOLD)
        self.assertIn("on hold", t.refused("Head", MERGE))
        t.do("Head", CLEAR)
        self.assertIsNone(t.refused("Head", MERGE))

    def test_a_void_applies_and_the_row_does_not_climb_back_while_held(self):
        t = XT(6)
        t.do("Head", HOLD)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual(t.stage, 4)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, [*REQ, "Scan"])
        read(t, H2)
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual(t.stage, 4)
        t.do("Head", CLEAR)
        self.assertEqual(t.stage, 5)

    def test_a_second_hold_holds_at_the_stage_the_row_is_at_then(self):
        t = XT(4)
        t.do("Head", HOLD)
        t.do("Head", CLEAR)
        read(t)
        t.green(H1, [*REQ, "Scan"])
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("Head", HOLD)
        self.assertEqual(t.stage, 5)

    def test_a_wait_stops_nothing(self):
        t = XT(4)
        t.do("Head", {"kind": "SET_WAITING_ON", "target": "x", "since": 1, "set_by": "Head"})
        read(t)
        self.assertEqual(t.stage, 5)

    def test_a_partial_row_held_stays_at_5_and_its_open_part_is_not_merged(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", MERGE)
        t.do("Head", HOLD)
        self.assertEqual(t.stage, 5)
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, [*REQ, "Scan"])
        read(t, H2)
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNotNone(t.refused("Head", dict(MERGE, head=H2)))
        t.do("Head", CLEAR)
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))
        self.assertEqual(t.stage, 6)

    def test_an_imported_held_row_goes_where_a_second_import_says(self):
        con = db.migrate(db.connect())
        row = {"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3", "src": "x", "hold": "w"}
        importer.import_rows(con, [row], "f.json", 1_700_000_000, XE)
        importer.import_rows(con, [dict(row, stage=4, pr=5)], "g.json", 1_700_005_000, XE, append=True)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 4)

    def test_a_hold_stored_before_this_rule_holds_at_the_stage_the_row_is_at(self):
        t = XT(4)
        t.do("Head", HOLD)
        t._st["context"]["hold_stage"] = None
        read(t)
        self.assertEqual(t.stage, 4)
        t.do("Head", CLEAR)
        self.assertEqual(t.stage, 5)

    def test_rebuild_gives_the_same_row(self):
        t = XT(4)
        t.do("Head", HOLD)
        read(t)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        was = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], was)

    def test_a_log_from_before_this_rule_folds_with_the_merge_it_had(self):
        """An accepted MERGED on a held row (old rule) is not evidence that is missing: it is folded and the row shows 6."""
        t = XT(6)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        for n, (by, ev) in enumerate((("Head", HOLD), ("Head", MERGE))):
            con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,?,?,ts+60,rulesets,to_state,? FROM events ORDER BY seq DESC LIMIT 1",
                        (db.canon(ev), by, f"x{n}", "S6" if n else "S5"))
        ledger.rebuild(con, XE)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 6)


class NotChecked(unittest.TestCase):
    ZERO = {"kind": "BUILD_LOG", "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}

    def at(self, t, h, by, ev):
        t.ts = self.e + int(h * H) - 60
        return t.refused(by, ev)

    def test_it_is_refused_when_the_pair_came_in_between(self):
        t = XT(2)
        self.e = t.s["stage_since"]
        self.at(t, 2, "CI", dict(self.ZERO))
        self.at(t, 5.9, "CI", dict(self.ZERO))
        self.assertIsNotNone(self.at(t, 6, "Scheduler", {"kind": "BUILD_NOT_CHECKED", "why": "log 2 is missing"}))
        self.assertIsNone(self.at(t, 6, "Scheduler", {"kind": "STAGE_RETURN", "reason": "x"}))

    def test_it_is_taken_when_a_log_is_missing(self):
        t = XT(2)
        self.e = t.s["stage_since"]
        self.at(t, 2, "CI", dict(self.ZERO))
        self.assertIsNone(self.at(t, 6, "Scheduler", {"kind": "BUILD_NOT_CHECKED", "why": "log 2 is missing"}))


if __name__ == "__main__":
    unittest.main()
