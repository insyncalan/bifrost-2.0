"""25-11 05:5x: the reader and the clocks skeptic on next19: 2 a build log taken under a hold folds as it was taken; 3 a review correction of a held stamped row in an old log folds; 7 a merge state stored by 0083983: not clean wins;
9 a hold pauses the stage 1 count too (ledger-rewrite-plan:197); 10 a reason of blanks of any kind is not checked; clocks 2: a stage 0 alert is owed again on a new entry that is dated before the last alert.
S4 for a builder put in place was built and taken out: an old log that resolved that escalation no longer folds (the replay split, ALAN). LIMIT: what a time typed ahead does to a visit, and evidence_at after a hold, are asked. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R2 (line 10 / the replay split): 'keep (b) for now; what cannot be applied stops that ticket only' (alan-box-lang-25-11.md:11 item 10 'ANSWERED R2'); Lang stale-labels-6a3ee89]"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

H = 3600
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "x"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "r"}
LOG = {"kind": "BUILD_LOG", "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


def stored(t):
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


class Folds(unittest.TestCase):
    def same(self, t):
        con = stored(t)
        was = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], was)

    def test_2_a_log_taken_at_the_shown_stage_folds(self):
        t = XT(2)
        t.do("Head", dict(HOLD))
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.do("CI", dict(LOG))
        self.assertEqual(len(t.s["build_logs"]), 1)
        self.same(t)

    def test_2_and_one_of_an_older_code_at_the_free_stage_folds_too(self):
        t = XT(1)
        t.do("Head", dict(HOLD))
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        self.assertEqual(len(view(XE.decide(t._st, "CI", dict(LOG), t.ts + 60, fold=True))["build_logs"]), 1)

    def test_3_a_review_correction_of_a_held_stamped_row_folds_and_is_refused_at_the_door(self):
        t = XT(0)
        t.do("Head", dict(HOLD))
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})
        self.assertEqual(view(XE.decide(t._st, "FDE", {"kind": "REVIEW_CHANGES"}, t.ts + 60, fold=True))["stage"], 0)
        self.assertIsNotNone(t.refused("FDE", {"kind": "REVIEW_CHANGES"}))

    def test_s4_is_out_the_old_log_folds(self):
        t = XT(2)
        for n in (1, 2):
            t.ts += 3 * H
            t.refused("Scheduler", {"kind": "STALLED"})
            t.do("Scheduler", {"kind": "CHASE"})
            if n == 1:
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": t.s["body_hash"]})
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 2, "reason": "r"})
        self.same(t)

    def test_7_a_merge_state_stored_by_0083983_not_clean_wins(self):
        for told in ({H2: "clean", H2[:8]: "dirty"}, {H2[:8]: "clean", H2: "dirty"}, {H2: "dirty", H2[:8]: "clean"}, {H2[:8]: "dirty", H2: "clean"}):
            t = XT(6)
            t._st["context"]["early_merge"] = dict(told)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
            self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "m" * 40}), told)


class Clocks(unittest.TestCase):
    def kinds(self, t, now):
        return [e["event"]["kind"] for e in scheduler.due("T", t.s, now)]

    def test_9_a_hold_pauses_the_stage_1_count_once(self):
        t = XT(1)
        e = t.s["stage_since"]
        t.ts = e + H - 60
        t.do("Head", dict(HOLD))
        t.ts = e + int(4.5 * H) - 60
        t.do("Head", dict(CLEAR))
        self.assertNotIn("BALANCE_COUNT", self.kinds(t, e + int(7.5 * H) - 1))
        self.assertIn("BALANCE_COUNT", self.kinds(t, e + int(7.5 * H)))
        t.ts = e + int(7.5 * H) - 60
        t.do("Scheduler", {"kind": "BALANCE_COUNT"})
        self.assertNotIn("BALANCE_COUNT", self.kinds(t, e + int(11.5 * H) - 1))
        self.assertIn("BALANCE_COUNT", self.kinds(t, e + int(11.5 * H)))

    def test_clocks_2_an_alert_of_the_visit_before_does_not_silence_the_next(self):
        t = XT(0)
        e = t.s["stage_since"]
        t.ts = e + 5 * H
        t.do("Scheduler", {"kind": "UNASSIGNED_ALERT"})
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})
        self.assertEqual(t.stage, 1)
        t.ts = e + 4 * H
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.assertEqual(t.stage, 0)
        self.assertIn("UNASSIGNED_ALERT", self.kinds(t, t.s["stage_since"] + 4 * H))

    def test_10_a_reason_of_blanks_of_any_kind_is_not_checked(self):
        for blank in ("", " ", " ", " ", "　", "﻿", "\xa0\t"):
            ev = scheduler.look_event(lambda _t: {"taken": False, "reason": blank}, "T")
            self.assertTrue(ev["reason"].strip(), repr(blank))
            self.assertIsNone(XT(2).refused("CI", ev), repr(blank))


class List10(unittest.TestCase):
    """Lang 05:52: F2 a close that names its PR in a way nobody can read is refused, never taken as another PR's; F1 a row frozen by older code is folded again from its log, so what was 'accepted' while it was frozen counts."""

    def test_f2_a_pr_that_is_no_number_is_refused(self):
        for kind, step in (("PR_CLOSED_UNMERGED", 6), ("PR_REVERTED", 7), ("DRIFT_DETECTED", 7)):
            for v in ("#41", {}, True, "", " ", [1], 1.5, -1, 0, "4x"):
                self.assertIsNotNone(XT(step).refused("CI", {"kind": kind, "pr": v}), (kind, v))
            t = XT(step)
            self.assertIsNone(t.refused("CI", {"kind": kind, "pr": str((t.s["pr"] or {})["number"])}), kind)
            self.assertLess(t.stage, step if step < 7 else 6, kind)
            t = XT(step)
            self.assertIsNone(t.refused("CI", {"kind": kind}), kind)

    def frozen(self, *between):
        """A row at 5, clean; the old code froze it on a junk event and 'accepted' what came after without applying it."""
        t = XT(6)
        con = stored(t)
        import json
        s = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        s["status"], s["error"] = "error", {"message": "x"}
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(s),))
        for n, (by, ev) in enumerate((("Head", {"kind": "MERGED", "head": 12345678, "merge_sha": "m"}), *between)):
            con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,?,?,ts+60,rulesets,'S5','S5' FROM events ORDER BY seq DESC LIMIT 1", (db.canon(ev), by, f"f{n}"))
        return con, t.ts + 60 * (len(between) + 3)

    def test_f1_what_came_while_the_row_was_frozen_counts(self):
        for between in (("CI", {"kind": "CHECK_RED", "name": "Tests passed", "head": H1}), ("Head", dict(HOLD)), ("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("FDE", {"kind": "BODY_EDITED", "hash": "v2"}), ("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9}),
                        ("CI", {"kind": "MERGE_STATE", "state": "dirty"}), ("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"})):
            con, ts = self.frozen(between)
            r = ledger.submit(con, {"ticket": "T", "event": {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}, "signed_by": "Head", "order_ref": "m", "ts": ts}, XE)
            self.assertEqual(r["status"], "rejected", between)
            was = [tuple(x) for x in con.execute("SELECT * FROM tickets")]
            ledger.rebuild(con, XE)
            c = view(ledger.load_state(con, "T"))
            self.assertLess(c["stage"], 6, between)

    def test_f1_with_nothing_between_it_goes_on_and_live_equals_the_rebuild(self):
        con, ts = self.frozen()
        self.assertEqual(ledger.submit(con, {"ticket": "T", "event": {"kind": "OWNER_SET", "owner": "banner"}, "signed_by": "Head", "order_ref": "o", "ts": ts}, XE)["status"], "accepted")
        was = view(ledger.load_state(con, "T"))
        ledger.rebuild(con, XE)
        now = view(ledger.load_state(con, "T"))
        self.assertEqual((was["owner"], was["stage"], was["version_events"]), (now["owner"], now["stage"], now["version_events"]))

    def test_f1_the_machine_itself_never_goes_on_with_a_frozen_row(self):
        from bifrost.common import Rejected
        t = XT(6)
        with self.assertRaises(Rejected):
            XE.decide(dict(t._st, status="error", error={"message": "x"}), "Head", {"kind": "OWNER_SET", "owner": "banner"}, t.ts + 60)

    def test_f1_a_log_that_no_longer_folds_refuses_the_event_and_says_so(self):
        con, ts = self.frozen(("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r", "points": list(POINTS)}))
        r = ledger.submit(con, {"ticket": "T", "event": {"kind": "OWNER_SET", "owner": "banner"}, "signed_by": "Head", "order_ref": "o", "ts": ts}, XE)
        self.assertEqual((r["status"], "frozen" in r["reason"], con.in_transaction), ("rejected", True, False))


class HostileC(unittest.TestCase):
    """Run of Lang's hostile C, 05:53: a value XState takes for one of its own actors froze the row for good; an author or a fixer that is no text passed every check of who is who; a tag check that is neither passed nor missed."""

    def test_a_value_that_looks_like_an_actor_is_refused_and_the_row_lives(self):
        for bad in ({"xstate$$type": 1, "id": "constructor"}, {"sessionId": 1, "send": 1, "ref": 1, "id": "x"}, {"a": [{"xstate$$type": 1}]}):
            t = XT(3)
            for by, ev in (("CI", {"kind": "ARGOS_RESULT", "result": bad}), ("Head", {"kind": "BY_EYE_NOTE", "point": bad}), ("CI", {"kind": "NAMED_TEST_FLAKY", "test": bad}), ("FDE", {"kind": "MAP_DRAFTED", "points": {"AP1": bad, "AP2": "Covered"}})):
                self.assertIsNotNone(t.refused(by, ev), (ev["kind"], bad))
            self.assertIsNone(t.refused("Head", {"kind": "OWNER_SET", "owner": "banner"}))

    def test_author_and_fixer_are_text(self):
        import xhelpers
        for v in ({"toString": 1}, ["fde-2", "x"], {"name": "fde-2"}, 5, " "):
            with self.assertRaises(Exception, msg=str(v)):
                XE.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": v}, 5)
            self.assertIsNotNone(XT(4).refused("CI", {"kind": "NEW_COMMIT", "head": H2, "fixed_by": v}), v)
        XE.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, 5)
        XE.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": None}, 5)

    def test_a_state_is_text_and_passed_is_true_or_false(self):
        for v in ({"toString": 1}, 5, [], True):
            self.assertIsNotNone(XT(4).refused("CI", {"kind": "MERGE_STATE", "state": v}), v)
        for v in ("false", "no", 1, 0, [], {}, "true"):
            self.assertIsNotNone(XT(8).refused("Head", {"kind": "TAG_CHECK", "passed": v}), v)
        for v in (True, False):
            self.assertIsNone(XT(8).refused("Head", {"kind": "TAG_CHECK", "passed": v}), v)


if __name__ == "__main__":
    unittest.main()
