"""25-11, the changes of one place that no test noticed (GAPS-4a2ae7b), groups old, open, tag and file: an event of an old log with a value the state machine would take for one of its own; the loops of a PARTIAL row, of a held row and of a row below
its escalation; the tag of an imported row at a withdrawal; the gate files' own names for a red check and a merge state that is not clean. LIMIT: where today's gate files cannot reach a line, its test edits a copy of a gate file (class Files)."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, rulesets  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from test_late_old_log_25_11 import old  # noqa: E402
from test_loops_firm_25_11 import again, changes, esc, red, saved  # noqa: E402
from test_partial_merge_25_11 import part2, STEPS  # noqa: E402
from test_stop_3_12 import log, stop  # noqa: E402
from test_tag_seen_25_11 import Row, W  # noqa: E402
from xhelpers import H1, H2, REQ, XE, XT  # noqa: E402

BAD = {"xstate$$type": 1}
MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
NOTE = ("Head", {"kind": "BY_EYE_NOTE", "point": "AP1"})                             # an event that moves nothing
HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "x"}


def folded(step, *events):
    con, _ = old(step, *events)
    ledger.rebuild(con, XE)
    return view(ledger.load_state(con, "T")), con


def plain(s):
    return {**{k: v for k, v in s.items() if k != "rule_changed"}, "flags": {k: v for k, v in s["flags"].items() if k != "unread"}}


def ready(t):
    t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
    t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})


class OldLog(unittest.TestCase):
    TAKES = (("FDE", 6, {"kind": "BODY_EDITED", "hash": "v2"}), ("Head", 6, {"kind": "SCOPE_CHANGE"}), ("FDE", 6, {"kind": "POINTS_EDITED"}), ("CI", 6, {"kind": "POINTS_VERSION_CHANGED"}), ("FDE", 6, {"kind": "POINT_MARKED_PROPOSAL"}),
             ("FDE", 6, {"kind": "NEWER_STAMP_OTHER_HASH"}), ("FDE", 6, {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}), ("CI", 6, {"kind": "NEW_COMMIT", "head": H2, "size": 9}),
             ("CI", 6, {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"}), ("CI", 6, {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": H1}), ("CI", 6, {"kind": "PR_CLOSED_UNMERGED"}), ("CI", 7, {"kind": "PR_REVERTED"}),
             ("CI", 7, {"kind": "DRIFT_DETECTED"}), ("Product Manager", 6, {"kind": "READY_CHECK_WITHDRAWN"}), ("CI", 6, {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"}), ("Product Manager", 8, {"kind": "DONE_APPROVAL_WITHDRAWN"}),
             ("Head", 2, {"kind": "BUILDER_RELEASED"}))

    def test_each_event_that_takes_something_away_counts_without_the_value(self):
        for by, step, ev in self.TAKES:
            s, con = folded(step, (by, dict(ev, x=BAD)))
            want = folded(step, (by, ev))[0]
            self.assertEqual(plain(s), plain(want), ev["kind"])
            self.assertNotEqual((s["stage"], s["blocked_by"]), (XT(step).stage, XT(step).s["blocked_by"]), ev["kind"])
            self.assertEqual([x["text"].count("could not be read, or not whole") for x in readapi.ticket(con, "T")["rule_changed"] if x["what"] == "event"], [1], ev["kind"])

    def test_at_the_door_each_is_refused(self):
        for by, step, ev in self.TAKES:
            self.assertIn("one of its own", XT(step).refused(by, dict(ev, x=BAD)) or "ACCEPTED", ev["kind"])

    def test_a_list_is_without_such_members_and_keeps_the_others(self):
        for bad in (BAD, {"sessionId": 1, "send": 1}):
            self.assertEqual(folded(6, ("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1", bad]}))[0]["points"], ["AP1"])
            self.assertEqual(folded(4, ("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": [bad, "AP2"]}))[0]["read"]["points"], ["AP2"])

    def test_only_both_names_together_are_the_machines_own(self):
        for v in ({"sessionId": 1}, {"send": 1}, {"sessionId": 1, "to": 1}, {"a": [{"send": "x"}]}):
            t = XT(3)
            self.assertIsNone(t.refused("CI", {"kind": "ARGOS_RESULT", "result": v}), v)
            self.assertEqual(t.s["flags"]["argos"], v)
            self.assertNotIn("unread", folded(3, ("CI", {"kind": "ARGOS_RESULT", "result": v}))[0]["flags"])
        self.assertIsNotNone(XT(3).refused("CI", {"kind": "ARGOS_RESULT", "result": {"sessionId": 1, "send": 1}}))

    def test_each_such_event_is_listed_and_no_other(self):
        s, con = folded(6, ("FDE", {"kind": "BODY_EDITED", "hash": "v2", "x": BAD}), NOTE, ("FDE", {"kind": "BODY_EDITED", "hash": "v3", "x": BAD}), NOTE, NOTE)
        seqs = [r[0] for r in con.execute("SELECT seq FROM events WHERE event LIKE '%BODY_EDITED%' ORDER BY seq")]
        self.assertEqual(([x["seq"] for x in readapi.ticket(con, "T")["rule_changed"] if x["what"] == "event"], s["flags"]["unread"]), (seqs, 2))


class OpenPart(unittest.TestCase):
    def ready(self, upto=len(STEPS)):
        t = part2()
        for _, step in STEPS[:upto]:
            step(t)
        return t

    def test_the_rows_own_count_at_5_is_kept_wherever_the_open_part_stands(self):           # Q11: "beside its own (5)"
        for upto in range(len(STEPS) + 1):
            t = self.ready(upto)
            for n in (1, 2):
                t.do("Head", {"kind": "MERGE_REFUSED", "reason": "x"})
                t.do(*NOTE)
                self.assertEqual((t.s["loops"]["5"]["attempts"], esc(t)), ({"_": n}, [5] if n == 2 else []), upto)

    def test_the_red_runs_of_the_open_part_are_shown(self):
        t = self.ready(2)
        for _ in range(3):
            red(t)
        t.do(*NOTE)
        self.assertEqual((t.stage, esc(t)), (5, [3]))
        self.assertIn("escalated to Head", t.s["blocked_by"])

    def test_a_shard_failure_of_a_row_that_waits_for_its_parts_is_not_the_done_checks(self):      # only a Released row's counts as the done-check's
        t = self.ready()
        t.do("CI", {"kind": "SHARD_FAILED"})
        self.assertEqual((t.stage, t.s["loops"]), (5, {}))


class Escalated(unittest.TestCase):
    def at(self, k):
        """A row whose loop of stage k is escalated, at k."""
        t = XT({0: None, 2: 2, 3: 3, 4: 4, 5: 6}[k])
        for n in range(3 if k == 3 else 2):
            if k == 0:
                t.do("FDE", {"kind": "REVIEW_CHANGES"})
            elif k == 2:
                t.ts += 2 * 3600
                t.do("Scheduler", {"kind": "CHASE"})
            elif k == 3:
                red(t)
            elif k == 4:
                changes(t, n)
            else:
                t.do("Head", {"kind": "MERGE_REFUSED", "reason": "x"})
        self.assertEqual((t.stage, esc(t)), (k, [k]))
        return t

    def test_the_row_says_so_at_its_stage_after_any_other_event(self):
        for k in (0, 2, 3, 4, 5):
            t = self.at(k)
            t.do(*NOTE)
            self.assertTrue(t.s["blocked_by"].startswith("escalated to "), (k, t.s["blocked_by"]))

    def test_a_stopped_build_says_so_at_1_too(self):                                         # the count of stage 2 is kept for the one STAGE_RETURN (ruled 25-11 00:35, C)
        t = self.at(2)
        log(t, 1, 2)
        log(t, 2, 5)
        stop(t)
        t.do(*NOTE)
        self.assertEqual((t.stage, esc(t)), (1, [2]))
        self.assertIn("escalated to Head", t.s["blocked_by"])

    def test_below_its_stage_the_row_says_what_it_waits_for_there(self):
        for k in (3, 4):
            t = self.at(k)
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do(*NOTE)
            self.assertEqual((t.stage, esc(t), "escalated" in t.s["blocked_by"]), (2, [k], False))

    def test_a_shard_failure_is_not_why_a_merged_row_waits(self):                            # ruling 7: it holds nothing
        t = XT(7)
        was = t.s["blocked_by"]
        t.do("CI", {"kind": "SHARD_FAILED"})
        t.do(*NOTE)
        self.assertEqual((t.stage, esc(t), t.s["blocked_by"]), (6, [6], was))

    def test_a_merge_waits_for_an_escalation_and_not_for_a_count(self):
        for n in (1, 2):
            t = XT(6)
            for _ in range(n):
                t.do("Head", {"kind": "MERGE_REFUSED", "reason": "x"})
            self.assertEqual(t.refused("Head", dict(MERGE)) is None, n == 1, n)
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 5, "reason": "r"})
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_a_row_stored_before_the_loops_merges(self):
        t = XT(6)
        del t._st["context"]["loops"]
        self.assertIsNone(t.refused("Head", dict(MERGE)))
        self.assertEqual(t.stage, 6)


class Held(unittest.TestCase):
    """On hold the loops go with the row as it would stand without the hold."""

    def test_the_count_of_a_stage_it_would_have_left_is_over(self):
        t = XT(3)
        red(t)
        t.do("Head", dict(HOLD))
        t.green(H1)
        self.assertEqual((t.stage, t.s["loops"]), (3, {}))

    def test_a_read_under_the_hold_counts_where_it_would_be_read(self):
        t = XT(3)
        t.do("Head", dict(HOLD))
        t.green(H1)
        changes(t)
        self.assertEqual((t.stage, t.s["loops"]["4"]["attempts"]), (3, {"_": 1}))


class Files(unittest.TestCase):
    """A gate file's loop is data: what it says holds, whatever the files of today say."""

    def rules(self, **over):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        for f in Path(rulesets.__file__).resolve().parent.parent.joinpath("rulesets").glob("*.json"):
            body = json.loads(f.read_text())
            if f.stem in over:
                body["loop"].update(over[f.stem])
            (d / f.name).write_text(json.dumps(body))
        e = XEngine(d)
        self.addCleanup(e.close)
        return e

    def test_a_count_of_stage_7_is_of_stage_7(self):
        t = XT(8, engine=self.rules(TAG={"counts": ["TAG_CHECK"]}))
        self.assertEqual((t.stage, t.s["loops"]["7"]["attempts"]), (7, {"_": 1}))
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.s["loops"]["7"]["attempts"], "6" in t.s["loops"]), ({"_": 2}, False))

    def test_a_loop_that_holds_nothing_holds_no_merge(self):
        for holds in (True, False):
            t = XT(6, engine=self.rules(MERGE_ARGOS={"holds": holds}))
            for _ in (1, 2):
                t.do("Head", {"kind": "MERGE_REFUSED", "reason": "x"})
            self.assertEqual((esc(t), t.refused("Head", dict(MERGE)) is None), ([5], not holds))

    def test_a_loop_of_a_later_stage_holds_no_merge(self):                                   # an escalated loop: the stage does not advance PAST it
        t = XT(7, engine=self.rules(DONE={"holds": True}))
        t.do("CI", {"kind": "SHARD_FAILED"})
        t.do("CI", {"kind": "PR_REVERTED"})
        again(t, H1)
        self.assertEqual((t.stage, esc(t)), (5, [6]))
        self.assertIsNone(t.refused("Head", dict(MERGE)))
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        self.assertEqual(t.stage, 6)


class Tag(unittest.TestCase):
    def test_a_withdrawal_takes_the_check_of_the_tag_away(self):                             # Q20: it ends only by a NEW tag and its check
        for r in (Row(8), Row(7)):
            r.tag("v1.3.9")
            self.assertEqual((r.s["stage"], r.s["tag"]["verified"]), (7, True))
            self.assertEqual(r.do(*W), "accepted")
            self.assertEqual((r.s["stage"], r.s["tag"]["name"], r.s["tag"]["verified"]), (6, "v1.3.9", None))
            self.assertTrue(r.same())

    def test_an_imported_row_with_no_tag_is_withdrawn(self):
        r = Row(7)
        self.assertIsNone(r.s["tag"])
        self.assertEqual(r.do(*W), "accepted")
        self.assertEqual((r.s["stage"], r.s["done_withdrawn"]), (6, {"tag": None, "seen": []}))
        self.assertEqual(r.tag("v1.4.0"), 7)
        self.assertTrue(r.same())

    def test_a_withdrawal_on_a_row_that_is_not_merged_moves_nothing(self):
        for step in (1, 3, 6):
            t = XT(step)
            was = (t.stage, t.s["read"], t.s["checks"])
            self.assertIsNone(t.refused(*W), step)
            self.assertEqual((t.stage, t.s["read"], t.s["checks"]), was)

    def test_the_names_kept_are_each_kept_once_in_whatever_order_they_were_told(self):
        for names in (("v1.4.0", "v1.3.9", "v1.4.0"), ("v1.3.9", "v1.4.0", "v1.4.0"), ("v1.4.0", "v1.3.9")):
            t = XT(7)
            for n in names:
                t.do("CI", {"kind": "TAG_OBSERVED", "name": n})
            self.assertEqual(t.s["tags_seen"], ["v1.3.9", "v1.4.0"], names)

    def test_a_withdrawal_with_no_tag_as_older_code_stored_it(self):
        def as_7a83c55(c):
            del c["done_withdrawn"]

        def as_0083983(c):
            del c["done_withdrawn"]
            c["last_void"] = None
            c["merged"]["withdrawn"] = True
        for store in (as_7a83c55, as_0083983):
            r = Row(7)
            r.do(*W)
            st = json.loads(r.con.execute("SELECT snapshot FROM tickets").fetchone()[0])
            store(st["context"])
            r.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
            self.assertEqual(r.do("Head", {"kind": "OWNER_SET", "owner": "banner"}), "accepted", store.__name__)
            self.assertEqual((r.s["done_withdrawn"], r.s["stage"]), ({"tag": None}, 6), store.__name__)
            self.assertEqual(r.tag("v1.4.0"), 7, store.__name__)


RED, SKIPPED, DIRTY = ({"kind": k} for k in ("REQUIRED_CHECK_RED", "REQUIRED_CHECK_SKIPPED", "MERGEABLE_NOT_CLEAN"))


class FileFacts(unittest.TestCase):
    """They name no head: they are about the open PR."""

    def test_with_no_pr_they_are_told_and_move_nothing(self):
        for ev in (RED, SKIPPED, DIRTY):
            for step in (None, 1, 2):
                t = XT(step)
                was = (t.stage, t.s["lint"], t.s["builder"])
                self.assertIsNone(t.refused("CI", dict(ev)), (ev, step))
                self.assertEqual((t.stage, t.s["lint"], t.s["builder"]), was)

    def test_a_withdrawn_ready_check_takes_no_evidence_of_the_head(self):
        t = XT(6)
        t.do("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"})
        self.assertEqual(t.stage, 0)
        ready(t)
        self.assertEqual((t.stage, t.s["merge_state"], t.refused("Head", dict(MERGE))), (5, "clean", None))

    def test_below_the_gate_a_red_or_skipped_check_ends_the_checks_and_their_approval(self):
        for ev in (RED, SKIPPED):
            t = XT(6)
            t.do("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"})
            t.do("CI", dict(ev))
            ready(t)
            self.assertEqual((t.stage, t.s["checks"], t.s["pt_ok"], t.s["read"]), (3, {}, None, None), ev)

    def test_the_approval_of_the_checks_gate_goes_with_them(self):                           # the checks told again, one is not: the gate is not open on what was approved before
        t = XT(4)
        t.do("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"})
        t.do("CI", dict(RED))
        ready(t)
        t.green(H1, REQ[1:])
        self.assertEqual(t.stage, 3)

    def test_a_merge_state_that_is_not_clean_takes_no_check(self):
        t = XT(3)
        t.green(H1, REQ[1:])
        was = t.s["checks"]
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("CI", dict(DIRTY))
        self.assertEqual((t.s["checks"], t.s["merge_state"], len(was)), (was, None, len(REQ) - 1))

    def test_at_in_reads_the_points_a_read_named_stay_as_after_the_check_itself(self):       # READ.json has no such line; gates-stages-0-4:180: the points that fail, named
        for ev, own in ((RED, "CHECK_RED"), (SKIPPED, "CHECK_SKIPPED")):
            t, u = XT(4), XT(4)
            for x in (t, u):
                changes(x)
            t.do("CI", dict(ev))
            u.do("CI", {"kind": own, "name": REQ[0], "head": H1})
            self.assertEqual((t.stage, t.s["read"]), (3, u.s["read"]), ev)
            self.assertEqual((t.s["read"]["verdict"], t.s["read"]["points"]), ("CHANGES", ["AP1"]))

    def test_of_a_merged_pr_they_take_nothing(self):                                         # an old log merged part 2 while its red runs were escalated: the row stands at 3, its PR is merged
        t = part2()
        for _, step in STEPS[:2]:
            step(t)
        for _ in range(3):
            red(t)
        for _, step in STEPS[2:]:
            step(t)
        con = saved(t)
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,'Head','old',ts+60,rulesets,'S5','S6' FROM events ORDER BY seq DESC LIMIT 1", (db.canon(dict(MERGE, head=H2)),))
        ledger.rebuild(con, XE)
        for n, ev in enumerate((None, DIRTY, RED)):
            if ev:
                self.assertEqual(ledger.submit(con, {"ticket": "T", "event": dict(ev), "signed_by": "CI", "order_ref": f"z{n}", "ts": t.ts + 9000 + n}, XE)["status"], "accepted")
            s = view(ledger.load_state(con, "T"))
            self.assertEqual((s["pr"]["state"], s["merge_state"], s["read"]["verdict"]), ("merged", "clean", "APPROVE"), ev)

    def test_an_event_that_voids_nothing_changes_nothing_of_the_row(self):                   # a row stored before its builders were kept
        for kind in ("ARGOS_ADVISORY_RED", "MACOS_SHARD_FAILED_OR_NOT_RUN", "NEW_HEAD_OTHER_PART"):
            t = XT(6)
            del t._st["context"]["pr"]["builders"]
            was = t.s["pr"]
            t.do("CI", {"kind": kind})
            self.assertEqual((t.s["pr"], t.stage), (was, 5), kind)


if __name__ == "__main__":
    unittest.main()
