"""Box 2.11, Jarvis 26-11 08:06 (WO-M22755): "no new field: P0 is read from the issue label 'priority:p0' (already on the issues, e.g. clark-plan #1604 #1607); if the head
has no label read, add that, not a field." At e123dee nothing reads issue labels (grep -rniE label build/bifrost build/xstate: only the TAG "label withheld" words). This adds the
label read where issue facts enter: ISSUE_OBSERVED takes 'labels', a list of text, stored with the other issue facts in `gh` (state, reason, seen_ts). Live, anything else is
refused; an old log folds as it was accepted (a bad value is not stored). A look that does not carry 'labels' did not read them: the labels seen before stay ("not checked" is
never "no change", core.mjs ISSUE_OBSERVED).
Jarvis 26-11 08:38 (WO-M22793): "keep e.labels in s.gh at core.mjs:962 and check at the ledger.py:229-230 MERGED pre-step ... Label match is case-insensitive on
'priority:p0' (store as GitHub gives it). Refusal words: 'REFUSED: row <N> is P0 (label priority:p0): <the rule it breaks>', one line". The engine decides one ticket
(worker.mjs:1-2), so the follow-up's row is read at the ledger door, before MERGED: PLAN 2.11 (build plan :73) "its follow-up ticket exists (stage 0, P0, v1.3)".
Jarvis 26-11 09:21 (WO-M22991, relayed by Wanda 09:31), verbatim: "(e) New text: REFUSED: follow-up row <F> of P0 row <N> is not P0 (label priority:p0): <rule>. (f) OK:
unknown follow-up id passes here; add one test pinning that pass; note in the plan that exists is the other 2.11 condition, still owed." <F> is the follow-up (T-next), <N> the
row whose MERGED is refused (T). Only live: a rebuild folds the merge as it was accepted."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402


def look(t, state="open", **kw):
    return {"kind": "ISSUE_OBSERVED", "state": state, "seen_ts": t.ts + 60, **kw}


def labels(t):
    return (t.s["gh"] or {}).get("labels")


class LabelRead(unittest.TestCase):
    def test_a_look_with_labels_stores_them_with_the_issue_facts(self):
        t = XT(2)
        t.do("CI", look(t, labels=["priority:p0", "bug"]))
        self.assertEqual((t.s["gh"]["state"], labels(t)), ("open", ["priority:p0", "bug"]))

    def test_an_empty_list_is_a_read_of_no_labels(self):
        t = XT(2)
        t.do("CI", look(t, labels=["priority:p0"]))
        t.do("CI", look(t, labels=[]))
        self.assertEqual(labels(t), [])

    def test_a_newer_look_replaces_the_labels(self):
        t = XT(2)
        t.do("CI", look(t, labels=["priority:p0"]))
        t.do("CI", look(t, labels=["priority:p1"]))
        self.assertEqual(labels(t), ["priority:p1"])

    def test_a_look_without_labels_keeps_the_labels_seen_before(self):
        t = XT(2)
        t.do("CI", look(t, labels=["priority:p0"]))
        t.do("CI", look(t))
        self.assertEqual(labels(t), ["priority:p0"])
        t.do("CI", look(t, "closed", reason="completed"))
        self.assertEqual(labels(t), ["priority:p0"])

    def test_a_look_that_never_carried_labels_adds_no_key(self):
        t = XT(2)
        t.do("CI", look(t))
        self.assertNotIn("labels", t.s["gh"])                                   # old snapshots and logs stay as they were

    def test_live_anything_but_a_list_of_text_is_refused(self):
        for bad in ("priority:p0", None, 1, {"name": "priority:p0"}, [1], [None], ["priority:p0", 2], [["priority:p0"]], [""], ["  "], [{"name": "priority:p0"}]):
            t = XT(2)
            r = t.refused("CI", look(t, labels=bad))
            self.assertIsNotNone(r, bad)
            self.assertIn("labels", r, bad)
            self.assertIsNone(t.s["gh"], bad)

    def test_a_refused_label_list_keeps_the_labels_seen_before(self):
        t = XT(2)
        t.do("CI", look(t, labels=["priority:p0"]))
        self.assertIsNotNone(t.refused("CI", look(t, "closed", labels="priority:p1")))
        self.assertEqual((t.s["gh"]["state"], labels(t)), ("open", ["priority:p0"]))

    def test_an_old_log_folds_a_bad_value_without_storing_it(self):
        t = XT(2)
        after = view(XE.decide(t._st, "CI", look(t, labels="priority:p0"), t.ts + 60, fold=True))
        self.assertEqual(after["gh"]["state"], "open")
        self.assertNotIn("labels", after["gh"])

    def test_a_fold_of_the_live_log_gives_the_same_labels(self):
        t = XT(2)
        t.do("CI", look(t, labels=["priority:p0", "area:merge"]))
        t.do("CI", look(t, "closed", reason="completed"))
        st = None
        for by, ev, ts in t.log:
            st = XE.decide(st, by, json.loads(json.dumps(ev)), ts, fold=True)
        self.assertEqual(view(st)["gh"], t.s["gh"])

    def test_through_the_ledger_and_a_rebuild(self):
        t = L(2)
        self.assertIsNone(t.do("CI", look(t, labels=["priority:p0"])))
        self.assertEqual(t.s["gh"]["labels"], ["priority:p0"])
        self.assertIsNotNone(t.do("CI", look(t, labels=[7])))
        self.assertEqual(t.s["gh"]["labels"], ["priority:p0"])
        self.assertTrue(t.rebuilt_equal())

    def test_only_ci_signs_a_look_with_labels(self):
        for role in ("Head", "FDE", "Product Manager", "Human"):
            t = XT(2)
            self.assertIsNotNone(t.refused(role, look(t, labels=["priority:p0"])), role)


FU = "T-next"                                                                    # the follow-up id XT.reach names in PARTS_SET
HEAD = "REFUSED: follow-up row T-next of P0 row T is not P0 (label priority:p0): "         # Jarvis 26-11 09:21 (e)


class Part:
    """Row T, part 1 of y naming T-next, at 5 with nothing left to wait for, in a ledger; the follow-up row T-next as the test makes it."""

    def __init__(self, y=2, parts=True):
        t = XT(6, parts=(1, y) if parts else None)
        self.con, self.n, self.ts = db.migrate(db.connect()), 0, t.ts
        for by, ev, ts in t.log:
            self.n += 1
            r = ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": ts}, XE)
            assert r["status"] == "accepted", (ev, r)

    def send(self, ticket, by, ev):
        self.n, self.ts = self.n + 1, self.ts + 60
        r = ledger.submit(self.con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": self.ts}, XE)
        return None if r["status"] == "accepted" else r.get("reason", r["status"])

    def look(self, ticket, lbl):
        assert self.send(ticket, "CI", {"kind": "ISSUE_OBSERVED", "state": "open", "seen_ts": self.ts + 60, "labels": list(lbl)}) is None

    def follow(self, lbl=("priority:p0",), release="1.3", stage=0):
        assert self.send(FU, "Head", {"kind": "CREATED", "hash": "f1", "points": ["AP1"], "author_actor": "pm-1"}) is None
        if release:
            assert self.send(FU, "Head", {"kind": "RELEASE_SET", "release": release}) is None
        if lbl is not None:
            self.look(FU, lbl)
        if stage >= 1:
            assert self.send(FU, "FDE", {"kind": "REVIEW_APPROVE", "hash": "f1", "actor": "fde-2", "lint_ok": True}) is None
            assert self.send(FU, "Product Manager", {"kind": "READY_SIGNED", "hash": "f1"}) is None
        return self

    def merge(self, head=H1):
        return self.send("T", "Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})

    def row(self, t="T"):
        return view(ledger.load_state(self.con, t))

    def merged(self):
        p = self.row()["parts"]
        return [m["pr"] for m in p["merged"]] if p else (self.row()["merged"] or {}).get("pr")

    def rejected(self):
        return [r[0] for r in self.con.execute("SELECT reason FROM rejected ORDER BY rowid")]


class FollowUpP0(unittest.TestCase):
    """Jarvis 26-11 08:38: the 2.11 check at the ledger's MERGED pre-step, on the follow-up's stored row."""

    def refused(self, p, rule):
        why = p.merge()
        self.assertEqual(why, HEAD + rule)
        self.assertNotIn("\n", why)                                              # one line
        self.assertEqual((p.row()["stage"], p.row()["merged"], p.merged()), (5, None, []))     # nothing merged, the row as it was
        self.assertIn(why, "\n".join(p.rejected()))                              # kept in `rejected` as every refusal at the door
        return why

    def test_control_a_p0_follow_up_at_stage_0_of_release_1_3_lets_part_1_merge(self):
        p = Part().follow()
        self.assertIsNone(p.merge())
        self.assertEqual((p.row()["stage"], p.merged()), (5, [2100]))

    def test_p0_among_other_labels_merges(self):
        p = Part().follow(["bug", "priority:p0", "clark-plan"])
        self.assertIsNone(p.merge())
        self.assertEqual(p.merged(), [2100])

    def test_the_label_matches_whatever_its_case_and_is_stored_as_github_gives_it(self):
        for lbl in ("Priority:P0", "PRIORITY:P0", "priority:P0"):
            with self.subTest(lbl=lbl):
                p = Part().follow([lbl])
                self.assertEqual(p.row(FU)["gh"]["labels"], [lbl])
                self.assertIsNone(p.merge())
                self.assertEqual(p.merged(), [2100])

    def test_a_follow_up_read_with_no_labels_is_refused(self):
        self.refused(Part().follow([]), "a 'Part of' merge needs its follow-up labelled priority:p0; its labels are []")

    def test_a_follow_up_whose_labels_were_never_read_is_refused(self):
        self.refused(Part().follow(None), "a 'Part of' merge needs its follow-up labelled priority:p0; its labels were never read")

    def test_other_labels_are_not_priority_p0(self):
        for lbl in (["priority:p1"], ["p0"], ["priority"], ["priority:p0-later"], ["priority: p0"], [" priority:p0 "], ["bug"]):
            with self.subTest(lbl=lbl):
                self.refused(Part().follow(lbl), f"a 'Part of' merge needs its follow-up labelled priority:p0; its labels are {json.dumps(lbl)}")

    def test_the_latest_look_counts(self):
        p = Part().follow([])
        p.look(FU, ["priority:p0"])
        self.assertIsNone(p.merge())
        p = Part().follow(["priority:p0"])
        p.look(FU, ["bug"])
        self.refused(p, "a 'Part of' merge needs its follow-up labelled priority:p0; its labels are [\"bug\"]")

    def test_the_label_on_the_row_itself_does_not_count(self):
        p = Part().follow([])
        p.look("T", ["priority:p0"])
        self.refused(p, "a 'Part of' merge needs its follow-up labelled priority:p0; its labels are []")

    def test_a_follow_up_not_in_the_ledger_passes_here(self):
        """Jarvis 26-11 09:21 (f): an unknown follow-up id (no stored row) passes this check; 'exists' is the other 2.11 condition, still owed."""
        p = Part()
        self.assertIsNone(ledger.load_state(p.con, FU))
        self.assertIsNone(p.merge())
        self.assertEqual((p.row()["stage"], p.merged(), p.rejected()), (5, [2100], []))

    def answer(self, p):
        p.n, p.ts = p.n + 1, p.ts + 60
        return ledger.submit(p.con, {"ticket": "T", "event": {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}, "signed_by": "Head", "order_ref": f"o{p.n}", "ts": p.ts}, XE)

    def test_an_unknown_follow_up_passes_marked_not_checked(self):
        """Jarvis 26-11 09:34 Q2 = B (Lang 2.11 c, b20): the pass of (f) is never silent: ledger.submit's answer carries one line under `not_checked` naming the
        follow-up and the row. Key and words are the builder's (Lang: not ruled)."""
        p = Part()
        ans = self.answer(p)
        self.assertEqual((ans["status"], p.merged(), p.rejected()), ("accepted", [2100], []))
        self.assertEqual(ans.get("not_checked"), "NOT CHECKED: follow-up row T-next of row T is not in the ledger: its P0 (label priority:p0), stage 0 and release 1.3 are not checked")
        self.assertNotIn("not_checked", json.dumps([json.loads(r[0]) for r in p.con.execute("SELECT event FROM events WHERE ticket = 'T'")]))     # the answer only, not the log

    def test_a_checked_follow_up_or_none_asked_has_no_not_checked_line(self):
        for name, p in (("P0 follow-up", Part().follow()), ("whole ticket", Part(parts=False))):
            with self.subTest(name):
                ans = self.answer(p)
                self.assertEqual((ans["status"], "not_checked" in ans), ("accepted", False))
        with self.subTest("part 1 of 1"):       # Jarvis 26-11 10:57 (WO-M23218) + 11:20 (WO-M23264): a 1-of-1 naming T-next (no row) is checked like x-of-y -> the NOT CHECKED marker
            ans = self.answer(Part(y=1))
            self.assertEqual((ans["status"], ans.get("not_checked")), ("accepted", "NOT CHECKED: follow-up row T-next of row T is not in the ledger: its P0 (label priority:p0), stage 0 and release 1.3 are not checked"))
        ans = self.answer(Part().follow([]))
        self.assertEqual((ans["status"], "not_checked" in ans), ("rejected", False))                                       # a refusal says its own words

    def test_a_follow_up_past_stage_0_is_refused(self):
        p = Part().follow(stage=1)
        self.assertEqual(p.row(FU)["stage"], 1)
        self.refused(p, "a 'Part of' merge needs its follow-up at stage 0; row T-next is at stage 1")

    def test_a_follow_up_of_another_release_is_refused(self):
        for rel, says in (("1.4", "release 1.4"), ("none", "release none"), (None, "no release"), ("1.30", "release 1.30")):
            with self.subTest(rel=rel):
                self.refused(Part().follow(release=rel), f"a 'Part of' merge needs its follow-up in release 1.3; row T-next has {says}")

    def test_a_release_of_the_1_3_group_is_v1_3(self):
        p = Part().follow(release="1.3.6")
        self.assertIsNone(p.merge())

    def test_a_later_part_needs_it_too(self):
        p = Part(y=3).follow()
        self.assertIsNone(p.merge())
        p.look(FU, [])
        self.assertIsNone(p.send("T", "Head", {"kind": "PARTS_SET", "x": 2, "y": 3, "follow_up_id": FU}))
        h = H2
        for by, ev in (("CI", {"kind": "PR_OPENED", "pr": 2101, "head": h, "size": 40}), ("FDE", {"kind": "MAP_DRAFTED", "points": {a: "Covered" for a in POINTS}}),
                       ("CI", {"kind": "CI_SCAN_GREEN", "head": h}), *(("CI", {"kind": "CHECK_GREEN", "name": n, "head": h}) for n in XE.config["required_checks"]),
                       ("FDE", {"kind": "READ_APPROVE", "head": h, "actor": "reader-1", "points": list(POINTS)}), ("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": h}),
                       ("CI", {"kind": "MERGE_STATE", "state": "clean"})):
            self.assertIsNone(p.send("T", by, ev), ev)
        why = p.merge(h)
        self.assertEqual(why, HEAD + "a 'Part of' merge needs its follow-up labelled priority:p0; its labels are []")
        self.assertEqual(p.merged(), [2100])

    def test_a_whole_ticket_needs_no_follow_up(self):
        p = Part(parts=False)
        self.assertIsNone(p.merge())
        self.assertEqual(p.row()["stage"], 6)

    def test_part_1_of_1_needs_no_follow_up(self):
        p = Part(y=1)
        self.assertIsNone(p.merge())
        self.assertEqual(p.merged(), [2100])

    def test_the_refusal_is_the_ledger_door_only_the_engine_and_a_rebuild_take_the_merge(self):
        p = Part().follow()
        self.assertIsNone(p.merge())
        p.look(FU, [])                                                           # the follow-up loses the label after the merge
        was = [tuple(r) for r in p.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(p.con, XE)
        self.assertEqual([tuple(r) for r in p.con.execute("SELECT * FROM tickets")], was)
        q = Part().follow([])
        XE.decide(ledger.load_state(q.con, "T"), "Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}, q.ts + 60)     # one ticket: the engine does not refuse it


if __name__ == "__main__":
    unittest.main()
