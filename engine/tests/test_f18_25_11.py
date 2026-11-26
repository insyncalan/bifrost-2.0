"""25-11 06:10, the Head (M19847, M19874: F18, FINAL): on a CLOSED row a refused edit is still a fact; REOPEN takes the row down as if the refused edits had landed (voids what the edit would have voided); MERGED is never accepted on the
old text. M19886 (06:17, FINAL, the safe side): READ_CHANGES, NEW_COMMIT, CHECK_RED, CHECK_SKIPPED and PR_CLOSED_UNMERGED refused on a closed row count the same way. How: the event is refused and written to `rejected` as before; when the
row is open again (REOPEN, or an issue seen open that ends an observed close) the ledger decides each of them on the open row, in order, and records what is accepted as an event of its own, with its own order, in the same transaction: a
rebuild gives the same row, and a retry of that order is a duplicate. What the open row refuses stays in `rejected`. The reader of 06:27 broke the first design (the events inside the REOPEN event): the class Reader. M19946 (06:41): a merge state that is
not clean, READY_CHECK_WITHDRAWN and TEST_RENAMED_OR_REMOVED too (READING: also MERGEABLE_NOT_CLEAN, REQUIRED_CHECK_RED and REQUIRED_CHECK_SKIPPED, the gate files' own names for such facts). 07:17: an amendment does not land (tests/test_rulings_0710). LIMIT: a row reopened by older code is not
looked at again."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

CLOSE = {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"}
MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


class L:
    def __init__(self, step):
        t = XT(step)
        self.con, self.n, self.ts = db.migrate(db.connect()), 0, t.ts
        for by, ev, ts in t.log:
            self.ts = ts - 60
            assert self.do(by, ev) is None, ev

    def do(self, by, ev):
        self.n, self.ts = self.n + 1, self.ts + 60
        r = ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": self.ts}, XE)
        return None if r["status"] == "accepted" else r.get("reason", r["status"])

    @property
    def s(self):
        return view(ledger.load_state(self.con, "T"))

    def rebuilt_equal(self):
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, XE)
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] == was


EDITS = (("FDE", {"kind": "BODY_EDITED", "hash": "v2"}), ("Head", {"kind": "SCOPE_CHANGE"}), ("FDE", {"kind": "POINTS_EDITED"}), ("CI", {"kind": "POINTS_VERSION_CHANGED"}), ("FDE", {"kind": "POINT_MARKED_PROPOSAL"}))


FACTS = (("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}), ("CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9}), ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"}),
         ("CI", {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": H1}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}))


class Wider(unittest.TestCase):
    """M19886: one test per event type."""

    def one(self, by, ev):
        t, u = L(6), L(6)
        t.do("Head", dict(CLOSE))
        self.assertIn("closed", t.do(by, dict(ev)) or "", ev["kind"])
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
        self.assertIsNotNone(t.do("Head", dict(MERGE)), ev["kind"])
        u.do(by, dict(ev))
        keep = ("stage", "pr", "lint", "builder", "map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "new_head_at_5", "fixers")
        self.assertEqual({k: t.s.get(k) for k in keep}, {k: u.s.get(k) for k in keep}, ev["kind"])
        self.assertEqual({k: v["attempts"] for k, v in t.s["loops"].items()}, {k: v["attempts"] for k, v in u.s["loops"].items()}, ev["kind"])
        self.assertTrue(t.rebuilt_equal(), ev["kind"])

    def test_read_changes(self):
        self.one(*FACTS[0])

    def test_new_commit(self):
        self.one(*FACTS[1])

    def test_check_red(self):
        self.one(*FACTS[2])

    def test_check_skipped(self):
        self.one(*FACTS[3])

    def test_pr_closed_unmerged(self):
        self.one(*FACTS[4])

    def test_the_three_of_06_41_and_the_files_own_names(self):
        for by, ev in (("CI", {"kind": "MERGE_STATE", "state": "dirty"}), ("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H1[:8]}), ("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"}), ("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"}),
                       ("CI", {"kind": "MERGEABLE_NOT_CLEAN"}), ("CI", {"kind": "REQUIRED_CHECK_RED"}), ("CI", {"kind": "REQUIRED_CHECK_SKIPPED"})):
            self.one(by, ev)

    def test_a_clean_merge_state_does_not_land(self):
        t = L(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9, "pure_merge_of_main": True})
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        t.do("FDE", {"kind": "READ_APPROVE", "head": "b" * 40, "actor": "r9", "points": list(POINTS)})
        t.do("Head", dict(CLOSE))
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("Head", {"kind": "REOPEN"})
        self.assertNotEqual(t.s["merge_state"], "clean")

    def test_a_push_and_then_a_merge_state_that_is_not_clean(self):                                      # the reader of 06:27, D
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9, "pure_merge_of_main": True})
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        t.do("Head", {"kind": "REOPEN"})
        self.assertIsNotNone(t.do("Head", dict(MERGE, head="b" * 40)))

    def test_several_in_order_and_what_grants_does_not_count(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        for by, ev in (FACTS[1], ("CI", {"kind": "CI_SCAN_GREEN", "head": "b" * 40}), ("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": "b" * 40}), ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": "b" * 40}),
                       ("FDE", {"kind": "READ_APPROVE", "head": "b" * 40, "actor": "r9", "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"}), ("Head", dict(MERGE, head="b" * 40))):
            self.assertIsNotNone(t.do(by, dict(ev)))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["pr"]["head"], t.s["ci_scan"], t.s["read"], t.s["merge_state"], t.s["stage"] < 5), ("b" * 40, None, None, None, True))
        self.assertTrue(t.rebuilt_equal())

    def test_a_changes_read_that_nobody_may_give_counts_for_nothing(self):
        for actor in ("fde-9", "FDE-9 ", "pm-1"):
            t = L(6)
            t.do("Head", dict(CLOSE))
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": actor, "points": ["AP1"]})
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual((t.s["stage"], t.s["read"]["verdict"]), (5, "APPROVE"), actor)

    def test_a_merged_row_s_facts_about_no_open_pr_count_for_nothing(self):
        for by, ev in FACTS:
            t = L(7)
            t.do("Head", dict(CLOSE))
            t.do(by, dict(ev))
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual((t.s["stage"], t.s["closed"]), (6, None), ev["kind"])


class F18(unittest.TestCase):
    def test_closed_refused_edit_reopen_then_a_merge_on_the_old_text_is_refused(self):
        for by, ev in EDITS:
            t = L(6)
            t.do("Head", dict(CLOSE))
            self.assertIn("closed", t.do(by, dict(ev)) or "", ev["kind"])
            self.assertIsNone(t.do("Head", {"kind": "REOPEN"}), ev["kind"])
            self.assertIsNotNone(t.do("Head", dict(MERGE)), ev["kind"])
            self.assertEqual((t.s["read"], t.s["stage"] < 5), (None, True), ev["kind"])
            self.assertTrue(t.rebuilt_equal(), ev["kind"])

    def test_it_lands_where_the_edit_would_have_taken_it(self):
        for by, ev in EDITS:
            t, u = L(6), L(6)
            t.do("Head", dict(CLOSE))
            t.do(by, dict(ev))
            t.do("Head", {"kind": "REOPEN"})
            u.do(by, dict(ev))
            keep = ("stage", "lint", "builder", "map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "body_hash", "points")
            self.assertEqual({k: t.s[k] for k in keep}, {k: u.s[k] for k in keep}, ev["kind"])

    def test_with_no_refused_edit_reopen_is_as_before(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        self.assertIsNotNone(t.do("Head", {"kind": "OWNER_SET", "owner": "banner"}))
        self.assertIsNotNone(t.do("CI", {"kind": "HEADER_EDITED"}))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.s["stage"], 5)
        self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_an_edit_by_a_role_that_may_not_sign_it_and_a_malformed_one_count_for_nothing(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        for by, ev in (("CI", {"kind": "SCOPE_CHANGE"}), ("FDE", {"kind": "BODY_EDITED"}), ("FDE", {"kind": "BODY_EDITED", "hash": "v1"}), ("FDE", {"kind": "BODY_EDITED", "hash": 5})):
            self.assertIsNotNone(t.do(by, ev))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], t.s["closed"]), (5, None))
        self.assertTrue(t.rebuilt_equal())

    def test_only_the_edits_since_this_close_count_and_once(self):
        t = L(6)
        self.assertIsNotNone(t.do("FDE", {"kind": "BODY_EDITED", "hash": "v1"}))                # refused on the open row: no change
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.s["stage"], 5)
        t.do("Head", dict(CLOSE))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], t.s["body_hash"]), (0, "v2"))
        for by, ev in (("FDE", {"kind": "BODY_EDITED", "hash": "v3"}), ("Head", dict(CLOSE)), ("Head", {"kind": "REOPEN"})):
            t.do(by, ev)
        self.assertEqual(t.s["body_hash"], "v3")
        self.assertEqual([json.loads(r[0])["kind"] for r in t.con.execute("SELECT event FROM events ORDER BY seq")][-7:], ["REOPEN", "CLOSE", "REOPEN", "BODY_EDITED", "BODY_EDITED", "CLOSE", "REOPEN"])

    def test_nobody_types_the_edits_into_a_reopen(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN", "refused_edits": [{"id": 1, "signed_by": "Head", "event": {"kind": "SCOPE_CHANGE"}}]})
        self.assertEqual(t.s["stage"], 5)

    def test_a_row_seen_open_again_is_reopened_the_same_way(self):
        t = L(8)
        t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "seen_ts": t.ts})
        self.assertEqual(t.s["closed"]["kind"], "shipped")
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "open", "seen_ts": t.ts})
        self.assertEqual((t.s["closed"], t.s["body_hash"], bool(t.s["edit_alarm"]), t.s["stage"]), (None, "v2", True, 7))
        self.assertTrue(t.rebuilt_equal())

    def test_a_delivered_row_stays_delivered_with_an_alarm_and_its_merge_reverted_is_not_merged_on_the_old_text(self):
        t = L(7)
        t.do("Head", dict(CLOSE))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], bool(t.s["edit_alarm"])), (6, True))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertIsNotNone(t.do("Head", dict(MERGE)))
        self.assertEqual(t.s["stage"], 0)


OBS = lambda t, state: {"kind": "ISSUE_OBSERVED", "state": state, "seen_ts": t.ts}  # noqa: E731
KEEP = ("stage", "closed", "pr", "lint", "builder", "map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "new_head_at_5", "fixers", "loops", "flags", "legacy", "held", "body_hash", "points", "blocked_by")


def on_hold(t):
    total, since = 0, None
    for kind, ts in t.con.execute("SELECT json_extract(event, '$.kind'), ts FROM events ORDER BY seq"):
        if kind in ("SET_HOLD", "HOLD"):
            since = ts
        elif kind in ("CLEAR_HOLD", "RESUME") and since is not None:
            total, since = total + ts - since, None
    return total


class Reader(unittest.TestCase):
    """25-11 06:27: the reader's event lists, each with the twin that was never closed."""

    def same(self, t, u, but=()):
        a, b = ({k: x.s.get(k) for k in KEEP if k not in but} for x in (t, u))
        for x in (a, b):
            for lp in x.get("loops", {}).values():
                lp.pop("since_ts", None)
                (lp.get("escalated") or {}).pop("since", None)
            (x.get("held") or {}).pop("ts", None)
        for x, row in ((a, t), (b, u)):                                                   # (the twin has two events fewer: each row's own time on hold, by its own events)
            self.assertEqual(x["flags"].pop("paused_total", 0), on_hold(row))
        self.assertEqual(a, b)
        self.assertTrue(t.rebuilt_equal())

    def both(self, step, before, closed, after=()):
        t, u = L(step), L(step)
        for x in (t, u):
            for by, ev in before:
                x.do(by, dict(ev))
            if x is t:
                self.assertIsNone(x.do("Head", dict(CLOSE)))
            for by, ev in closed:
                r = x.do(by, dict(ev))
                if x is t:
                    self.assertIn("the ticket is closed", r or "", ev)
            if x is t:
                self.assertIsNone(x.do("Head", {"kind": "REOPEN"}))
            for by, ev in after:
                x.do(by, dict(ev))
        self.same(t, u)
        return t

    def test_a1_a_look_at_the_issue_while_the_head_s_close_stays_takes_nothing(self):
        for by, ev in (*EDITS, *FACTS):
            t = L(6)
            t.do("Head", dict(CLOSE))
            t.do(by, dict(ev))
            t.do("CI", OBS(t, "open"))
            self.assertIsNotNone(t.s["closed"])
            t.do("CI", OBS(t, "closed"))
            t.do("Head", {"kind": "REOPEN"})
            self.assertIsNotNone(t.do("Head", dict(MERGE)), ev["kind"])
            self.assertTrue(t.rebuilt_equal())

    def test_a1_looks_in_every_order_while_the_head_s_close_stays(self):
        for first in ((), ("closed",), ("closed", "open")):
            for looks in (("closed", "open"), ("open", "closed", "open"), ("closed", "open", "closed", "open")):
                t = L(6)
                for x in first:
                    t.do("CI", OBS(t, x))
                t.do("Head", dict(CLOSE))
                t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
                for x in looks:
                    t.do("CI", OBS(t, x))
                self.assertIsNotNone(t.s["closed"])
                t.do("Head", {"kind": "REOPEN"})
                self.assertEqual(t.s["body_hash"], "v2", (first, looks))

    def test_a3_a_former_builder_s_changes_and_a_push_of_another_shape(self):
        self.both(6, [("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})], [("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "fde-9", "points": ["AP1"]})])
        self.both(6, [], [("CI", {"kind": "NEW_COMMIT", "head": H2, "size": "9"}), ("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": "yes"})])

    def test_a4_several_on_a_held_row(self):
        hold = ("Head", {"kind": "SET_HOLD", "why": "x", "release_condition": "y"})
        ready = [hold] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1}) for n in (*REQ, "Scan")] + [("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r1", "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]
        red = ("CI", {"kind": "CHECK_RED", "name": "macOS", "head": H1, "cause": "x"})
        for closed in ([red, ("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]})],
                       [("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True}), ("FDE", {"kind": "READ_CHANGES", "head": H2, "actor": "r2", "points": ["AP1"]})]):
            t = self.both(3, ready, closed)
            self.assertTrue(t.s["held"])
            t = self.both(3, ready, closed, [("Head", {"kind": "CLEAR_HOLD", "reason": "y"})])
            self.assertFalse(t.s["held"])
            for head in (H1, H2):
                self.assertIsNotNone(t.do("Head", dict(MERGE, head=head)))

    def test_a5_a_row_frozen_by_older_code_and_closed_meanwhile(self):
        t = L(6)
        st = ledger.load_state(t.con, "T")
        st["status"], st["error"] = "error", {"message": "x"}
        t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        t.con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) SELECT ticket,?,'Head','zz',ts+60,rulesets,to_state,to_state FROM events ORDER BY seq DESC LIMIT 1", (db.canon(CLOSE),))
        t.ts += 60
        self.assertIn("the ticket is closed", t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"}) or "")
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
        self.assertIsNotNone(t.do("Head", dict(MERGE)))
        self.assertEqual(t.s["body_hash"], "v2")

    def test_a7_a_return_is_counted_once(self):
        for ev in (("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9}), ("CI", {"kind": "CHECK_RED", "name": "Scan", "head": H1, "cause": "x"}), ("CI", {"kind": "CHECK_SKIPPED", "name": "Scan", "head": H1})):
            self.both(6, [], [ev])

    def test_a9_refusals_of_an_earlier_close_that_older_code_opened(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        t.ts += 60
        st = XE.decide(ledger.load_state(t.con, "T"), "Head", {"kind": "REOPEN"}, t.ts)                      # as older code wrote it: nothing lands
        ledger._write(t.con, "T", "Head", {"kind": "REOPEN"}, "old", t.ts, XE, ledger.load_state(t.con, "T"), st)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v3"})
        for c in (1, 2):
            t.do("Head", dict(CLOSE))
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual(t.s["body_hash"], "v3")

    def test_a9_a_close_recorded_before_the_mark_was_kept(self):
        t = L(6)
        old = XE.decide(ledger.load_state(t.con, "T"), "Head", dict(CLOSE), t.ts + 60)
        ledger._write(t.con, "T", "Head", dict(CLOSE), "old", t.ts + 60, XE, ledger.load_state(t.con, "T"), old)
        t.ts += 60
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        t.do("CI", OBS(t, "closed"))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], t.s["body_hash"]), (0, "v2"))

    # the second reader and the fuzz of 07:00 on 1d92de7
    def send(self, t, by, ev, ref, dt=60, **more):
        t.ts += 60
        return ledger.submit(t.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": ref, "ts": t.ts - 60 + dt, **more}, XE)

    def test_one_order_for_the_edit_and_for_the_reopening(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        self.send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "M100")
        self.assertEqual(self.send(t, "Head", {"kind": "REOPEN"}, "M100")["status"], "accepted")
        self.assertEqual(t.s["body_hash"], "v2")
        self.assertIsNotNone(t.do("Head", dict(MERGE)))
        self.assertEqual(self.send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "M100")["status"], "duplicate")
        t.do("Head", dict(CLOSE))                                                                        # and it lands once
        n = t.con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.con.execute("SELECT COUNT(*) FROM events").fetchone()[0], n + 1)
        self.assertTrue(t.rebuilt_equal())

    def test_one_order_for_the_push_and_for_a_look(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        self.send(t, "CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9}, "RUN-7")
        self.send(t, "CI", OBS(t, "open"), "RUN-7")
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.s["pr"]["head"], H2)
        self.assertIsNotNone(t.do("Head", dict(MERGE)))

    def test_two_events_under_one_order_both_refused(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        self.send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "O")
        self.send(t, "CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9}, "O")
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["body_hash"], t.s["pr"]["head"]), ("v2", H2))
        self.assertTrue(t.rebuilt_equal())

    def test_an_order_the_store_refuses_keeps_no_row_closed(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        self.assertEqual(self.send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "\x00abc")["status"], "rejected")
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))

    def test_what_the_rejected_table_holds_keeps_no_row_closed(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        good = {"ticket": "T", "event": {"kind": "SCOPE_CHANGE"}, "signed_by": "Head", "order_ref": "g", "ts": t.ts}
        for payload in (5, [], "x", None, {}, {"unserialisable": "x"}, *({k: v for k, v in good.items() if k != d} for d in good), {**good, "order_ref": None}, {**good, "order_ref": [1]}, {**good, "signed_by": ["Head"]}, {**good, "event": {"kind": ["x"]}}):
            t.con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?, 'T', 'Head', 'the ticket is closed (withdrawn): only REOPEN is accepted', ?)", (t.ts + 60, json.dumps(payload)))
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))

    def test_an_edit_with_something_beside_it_that_cannot_be_kept_lands(self):
        deep = {}
        for _ in range(200):
            deep = {"a": deep}
        for more in (float("nan"), 2 ** 60, {1: 2}, deep, {"a": 1, 2: 3}):
            t = L(6)
            t.do("Head", dict(CLOSE))
            self.send(t, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "x1", more=more)
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual(t.s["body_hash"], "v2", repr(more)[:40])

    def test_old_a_the_sender_s_clock_is_behind_the_close(self):
        t = L(6)
        self.raw(t, "Head", dict(CLOSE))
        t.con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?, 'T', 'FDE', 'the ticket is closed (withdrawn): only REOPEN is accepted', ?)",
                      (t.ts - 30, json.dumps({"ticket": "T", "event": {"kind": "BODY_EDITED", "hash": "v2"}, "signed_by": "FDE", "order_ref": "old", "ts": t.ts - 30})))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.s["body_hash"], "v2")

    def test_old_b_opened_by_a_look(self):
        for last, before in (("look", ()), ("close", ()), ("look", (dict(CLOSE), {"kind": "REOPEN"})), ("close", (dict(CLOSE), {"kind": "REOPEN"}))):
            t = L(8)
            for ev in before:
                self.raw(t, "Head", ev)
            self.raw(t, "CI", OBS(t, "closed"))
            t.con.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (?, 'T', 'FDE', 'the ticket is closed (shipped): only REOPEN is accepted', ?)",
                          (t.ts + 10, json.dumps({"ticket": "T", "event": {"kind": "BODY_EDITED", "hash": "v2"}, "signed_by": "FDE", "order_ref": "old", "ts": t.ts + 10})))
            self.raw(t, "CI", OBS(t, "open"))
            t.do("FDE", {"kind": "BODY_EDITED", "hash": "v3"})
            if last == "close":      # moved with 2.10 (Jarvis 26-11 08:38; 09:21 (a), 10:00): was the Head's CLOSE taken, then REOPEN
                with self.assertRaises(Rejected) as refused:
                    self.raw(t, "Head", dict(CLOSE))
                self.assertTrue(str(refused.exception).startswith("the close is refused: done-check void: BODY_EDITED at "), str(refused.exception))
                self.assertEqual((t.s["body_hash"], t.s["closed"]), ("v3", None), last)
                continue
            self.raw(t, *(("CI", OBS(t, "closed")) if last == "look" else ("Head", dict(CLOSE))))
            t.do(*(("CI", OBS(t, "open")) if last == "look" else ("Head", {"kind": "REOPEN"})))
            self.assertEqual((t.s["body_hash"], t.s["closed"]), ("v3", None), last)

    def test_a_typed_mark_does_nothing(self):
        for mark in (2 ** 53 - 1, True, -1, "x", 1.5):
            t = L(6)
            t.do("FDE", {"kind": "HEADER_EDITED", "rejected_upto": mark})
            t.do("Head", dict(CLOSE, rejected_upto=mark))
            t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "rejected_upto": mark})
            t.do("Head", {"kind": "REOPEN", "rejected_upto": mark})
            self.assertEqual(t.s["body_hash"], "v2", mark)

    def test_the_log_is_the_same_when_it_is_delivered_twice(self):                                         # Lang 07:02 (4.3)
        logs = []
        for times in (1, 2):
            t = L(6)
            for by, ev, ref in (("CI", {"kind": "NO_SUCH"}, "n"), ("Head", dict(CLOSE), "c"), ("FDE", {"kind": "BODY_EDITED", "hash": "v2"}, "e"), ("Head", {"kind": "REOPEN"}, "r"), ("Head", dict(CLOSE), "c2")):
                for _ in range(times):
                    ledger.submit(t.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": ref, "ts": t.ts + 60}, XE)
            logs.append([tuple(r) for r in t.con.execute("SELECT seq, ticket, event, signed_by, order_ref, ts FROM events ORDER BY seq")])
        self.assertEqual(logs[0], logs[1])

    def test_the_reason_the_sender_is_given_is_as_before(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        self.assertEqual(t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"}), "the ticket is closed (withdrawn): only REOPEN is accepted")
        t.do("Head", {"kind": "REOPEN"})
        why = t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.assertEqual([r[0] for r in t.con.execute("SELECT reason FROM rejected ORDER BY id DESC LIMIT 1")], [why])

    def raw(self, t, by, ev):                                                                                 # as older code wrote it: no mark, nothing lands
        was, t.ts, t.n = ledger.load_state(t.con, "T"), t.ts + 60, t.n + 1
        ledger._write(t.con, "T", by, ev, f"old{t.n}", t.ts, XE, was, XE.decide(was, by, ev, t.ts))

    def test_a9_two_closes_of_older_code(self):
        t = L(6)
        self.raw(t, "Head", dict(CLOSE))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.raw(t, "Head", {"kind": "REOPEN"})
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v3"})
        self.raw(t, "Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(t.s["body_hash"], "v3")

    def test_a9_the_mark_counts_and_not_the_time_the_sender_gave(self):
        t = L(8)
        t.do("CI", OBS(t, "closed"))
        ledger.submit(t.con, {"ticket": "T", "event": {"kind": "BODY_EDITED", "hash": "v2"}, "signed_by": "FDE", "order_ref": "late", "ts": t.ts + 6000}, XE)
        self.raw(t, "CI", OBS(t, "open"))
        for _ in (1, 2):
            t.do("CI", OBS(t, "closed"))
            t.do("CI", OBS(t, "open"))
            self.assertEqual((t.s["body_hash"], t.s["closed"]), ("v1", None))

    def test_what_was_refused_for_another_reason_does_not_land(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        for env in ({"ticket": "T", "event": {"kind": "BODY_EDITED", "hash": "v2"}, "signed_by": "FDE", "ts": t.ts + 1}, {"ticket": "T", "event": {"kind": "BODY_EDITED", "hash": "v2"}, "signed_by": "FDE", "order_ref": "q", "ts": "x"}):
            self.assertEqual(ledger.submit(t.con, env, XE)["status"], "rejected")
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
        self.assertEqual(t.s["stage"], 5)

    def test_a10_one_order_counts_once_however_often_it_was_sent(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        env = {"ticket": "T", "event": {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}, "signed_by": "FDE", "order_ref": "same", "ts": t.ts + 60}
        for _ in (1, 2):
            self.assertEqual(ledger.submit(t.con, env, XE)["status"], "rejected")
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(ledger.submit(t.con, dict(env, ts=t.ts + 60), XE)["status"], "duplicate")
        self.assertEqual((t.s["loops"]["4"]["attempts"], t.s["loops"]["4"]["escalated"]), ({"_": 1}, None))

    def test_11_to_13_nothing_typed_keeps_a_row_closed_or_counts_as_an_edit(self):
        for before, closed in (([], [("FDE", {"kind": "BODY_EDITED", "hash": "v2", "x": {"xstate$$type": 1}})]), ([("CI", {"kind": "ACTIVITY", "what": "x", "refused_edits": 5})], []),
                               ([("CI", {"kind": "ACTIVITY", "what": "x", "rejected_upto": 2 ** 53 - 1})], [("FDE", {"kind": "BODY_EDITED", "hash": "v2"})])):
            t = L(6)
            for by, ev in before:
                t.do(by, dict(ev))
            t.do("Head", dict(CLOSE, rejected_upto=2 ** 53 - 1))
            for by, ev in closed:
                t.do(by, dict(ev))
            self.assertIsNone(t.do("Head", {"kind": "REOPEN", "rejected_upto": 2 ** 53 - 1}))
            if closed and "x" not in closed[0][1]:
                self.assertEqual(t.s["body_hash"], "v2")
            self.assertTrue(t.rebuilt_equal())

    def test_an_imported_row(self):
        from bifrost import importer
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 9, "stage": 5, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}], "f.json", 1_700_000_000, XE)
        for n, (by, ev) in enumerate((("Head", dict(CLOSE)), ("FDE", {"kind": "BODY_EDITED", "hash": "v2"}), ("Head", {"kind": "REOPEN"}))):
            ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{n}", "ts": 1_700_000_100 + n}, XE)
        s = view(ledger.load_state(con, "9"))
        self.assertEqual((s["stage"], s["legacy"], s["body_hash"]), (0, None, "v2"))

    def test_the_whole_is_one_transaction(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        was = [tuple(r) for r in t.con.execute("SELECT * FROM events")]

        class Dies:
            versions = XE.versions

            def decide(self, st, by, ev, ts, fold=False):
                if ev["kind"] == "BODY_EDITED":
                    raise RuntimeError("the machine did not answer")
                return XE.decide(st, by, ev, ts, fold)
        with self.assertRaises(RuntimeError):
            ledger.submit(t.con, {"ticket": "T", "event": {"kind": "REOPEN"}, "signed_by": "Head", "order_ref": "q", "ts": t.ts + 60}, Dies())
        self.assertEqual([tuple(r) for r in t.con.execute("SELECT * FROM events")], was)
        self.assertIsNotNone(t.s["closed"])
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
        self.assertEqual(t.s["body_hash"], "v2")


if __name__ == "__main__":
    unittest.main()
