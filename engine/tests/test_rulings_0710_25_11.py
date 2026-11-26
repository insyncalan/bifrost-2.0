"""25-11 07:10 and 07:12, the Head. FINAL (M20016): PR_REVERTED and DRIFT_DETECTED on a closed MERGED row void when it is open again (a revert on a closed row is still recorded as an alarm, ruling C); nothing new for an unmerged row. 07:17 (M20045, M20048): FINAL: PART_COUNT_CHANGED, PARTS_SET and another map land, an amendment does not; PROVISIONAL: a wrong tag. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R8: 'it lands at REOPEN'; Alan 14:31 item 1: 'C7: yes, widen ruling C as Lang's draft sheet says.' (lang-alan-questions-25-11-v2.md:12 (R8 = ruling C: a revert or wrong tag told on a closed row)); Lang stale-labels-6a3ee89]
PROVISIONAL, to the Human 08:00: a named flaky test: the merge waits (INV:49), any on the row, until the map carries test names; the way on is ruled at 07:37: TEST_RENAMED_OR_REMOVED naming it. Q20 (M20025): a withdrawal of [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R6: 'keep, and a second way out (CI says it is stable)' (lang-open-rulings-25-11.md:115); Lang stale-labels-6a3ee89]
an imported row ends only by a NEW tag and its check: an exact name (INV:86), observed by CI, not seen on the row before the LATEST withdrawal."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
T = 1_700_000_000


class Late(unittest.TestCase):
    KEEP = ("stage", "merged", "pr", "parts", "done", "tag", "map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "closed", "late_alarm")

    def twin(self, step, ev, opened):
        t, u = L(step), L(step)
        t.do("Head", dict(CLOSE)) if opened == "REOPEN" else t.do("CI", OBS(t, "closed"))
        self.assertIsNotNone(t.s["closed"])
        for x in (t, u):
            x.do("CI", dict(ev))
        t.do("Head", {"kind": "REOPEN"}) if opened == "REOPEN" else t.do("CI", OBS(t, "open"))
        a, b = ({k: x.s.get(k) for k in self.KEEP} for x in (t, u))
        if step == 8 and a["tag"] and b["tag"]:                                                        # (Q1: the reopening takes the tag check, and only that)
            self.assertEqual((a["tag"]["verified"], b["tag"].pop("verified")), (None, True))
            a["tag"].pop("verified")
        self.assertEqual(a, b, (step, ev, opened))
        self.assertTrue(t.rebuilt_equal())
        return t

    def test_a_revert_and_a_drift_land_for_a_merged_row(self):
        for ev in ({"kind": "PR_REVERTED"}, {"kind": "PR_REVERTED", "pr": 2100}, {"kind": "PR_REVERTED", "pr": 9}, {"kind": "DRIFT_DETECTED"}, {"kind": "DRIFT_DETECTED", "pr": 9}):
            for step, opened in ((7, "REOPEN"), (8, "REOPEN"), *(((8, "look"),) if ev["kind"] == "DRIFT_DETECTED" else ())):      # (a revert lands at REOPEN only: ruling c, 10:29, test_look_alarm)
                t = self.twin(step, ev, opened)
                self.assertEqual(t.s["merged"] is None, ev.get("pr") != 9, (step, ev))

    def test_nothing_new_for_an_unmerged_row(self):
        for ev in ({"kind": "PR_REVERTED"}, {"kind": "DRIFT_DETECTED"}):
            t = L(6)
            t.do("Head", dict(CLOSE))
            t.do("CI", dict(ev))
            t.do("Head", {"kind": "REOPEN"})
            self.assertEqual((t.stage if hasattr(t, "stage") else t.s["stage"]), 5)
            self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_the_alarm_is_there_while_it_is_closed_and_the_revert_counts_once(self):
        t = L(7)
        t.do("Head", dict(CLOSE))
        self.assertIsNone(t.do("CI", {"kind": "PR_REVERTED"}))
        self.assertEqual((t.s["stage"], "PR_REVERTED" in t.s["late_alarm"]["text"]), (6, True))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["merged"], t.s["late_alarm"]), (None, None))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(t.do("Head", dict(MERGE)))
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertIsNotNone(t.s["merged"])

    def test_a_wrong_tag_lands(self):
        for opened in ("REOPEN",):                                                                    # (07:17, PROVISIONAL; a look lands no alarm: ruling c, 10:29)  [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R8: 'it lands at REOPEN'; Alan 14:31 item 1: 'C7: yes, widen ruling C as Lang's draft sheet says.' (lang-alan-questions-25-11-v2.md:12 (R8 = ruling C: a revert or wrong tag told on a closed row)); Lang stale-labels-6a3ee89]
            t, u = L(8), L(8)
            t.do("CI", OBS(t, "closed")) if opened == "look" else t.do("Head", dict(CLOSE))
            for x in (t, u):
                x.do("CI", {"kind": "WRONG_TAG"})
            self.assertIsNotNone(t.s["late_alarm"])
            t.do("CI", OBS(t, "open")) if opened == "look" else t.do("Head", {"kind": "REOPEN"})
            self.assertEqual((t.s["stage"], t.s["tag"], t.s["late_alarm"]), (u.s["stage"], u.s["tag"], None))
            self.assertTrue(t.s["tag"]["wrong"] and t.rebuilt_equal())

    def test_parts_the_count_and_the_map_land(self):                                                  # (07:17, FINAL)
        for by, ev in (("CI", {"kind": "PART_COUNT_CHANGED"}), ("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}), ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "another" for p in POINTS}})):
            t, u = L(6), L(6)
            t.do("Head", dict(CLOSE))
            for x in (t, u):
                x.do(by, dict(ev))
            t.do("Head", {"kind": "REOPEN"})
            keep = ("stage", "parts", "map", "ci_scan", "read", "merge_state", "flags", "blocked_by", "lint")
            self.assertEqual({k: t.s.get(k) for k in keep}, {k: u.s.get(k) for k in keep}, ev["kind"])
            self.assertEqual(t.do("Head", dict(MERGE)) is None, u.do("Head", dict(MERGE)) is None, ev["kind"])
            self.assertTrue(t.rebuilt_equal())

    def test_an_amendment_does_not_land(self):                                                        # (07:17, FINAL: and does not stamp v2)
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"})
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["body_hash"], t.s["lint"]["hash"], t.s["stage"]), ("v1", "v1", 5))

    def test_the_part_that_is_named(self):
        t = L(7)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        t.do("Head", dict(CLOSE))
        t.do("CI", {"kind": "PR_REVERTED", "pr": 777})
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(len(t.s["parts"]["merged"]), 1)
        t.do("Head", dict(CLOSE))
        t.do("CI", {"kind": "PR_REVERTED", "pr": 2100})
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(len(t.s["parts"]["merged"]), 0)


class Flaky(unittest.TestCase):
    SAYS = "named test is flaky"

    def test_the_merge_waits(self):
        for ev in ({"test": "a", "point": "AP1"}, {"test": "a"}, {}):
            for at in (3, 5, 6):
                t = XT(at)
                t.do("CI", {"kind": "NAMED_TEST_FLAKY", **ev})
                t.green(H1, (*REQ, "Scan"))
                t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertIn(self.SAYS, t.refused("Head", dict(MERGE)) or "", (ev, at))
                self.assertEqual(t.stage, 5)
                self.assertIn(self.SAYS, t.s["blocked_by"])

    def ready(self, t, head=H1, points=None):
        t.refused("FDE", {"kind": "MAP_DRAFTED", "points": points or {p: "Covered" for p in POINTS}})
        t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        t.green(head, (*REQ, "Scan"))
        t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
        t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})

    def test_the_way_on(self):                                                                         # (07:37, PROVISIONAL: only this one; test_rulings_0737)  [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R6: 'keep, and a second way out (CI says it is stable)': TEST_RENAMED is no longer the only way out (lang-alan-questions-25-11-v2.md:10); Lang stale-labels-6a3ee89]
        t = XT(6)
        t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "a"})
        for name, ok in (("b", False), ("a", True)):
            t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": name})
            self.ready(t)
            self.assertEqual(t.refused("Head", dict(MERGE)) is None, ok, name)

    def test_an_old_log_folds(self):
        t = XT(6)
        t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "a"})
        self.assertEqual(t.E.decide(t._st, "Head", dict(MERGE), t.ts + 1, fold=True)["context"]["stage"], 6)


class Q20(unittest.TestCase):
    def row(self, *names):
        self.con, self.n = db.migrate(db.connect()), 0
        importer.import_rows(self.con, [{"row": 9, "stage": 7, "title": "t", "owner": "cap", "release": "1.3.6", "src": "x", "pr": 5}], "f.json", T, XE)
        for x in names:
            self.tag(x)
        return self.do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})

    def do(self, by, ev):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{self.n}", "ts": T + 100 + 60 * self.n}, XE)
        assert r["status"] == "accepted", r
        return view(ledger.load_state(self.con, "9"))["stage"]

    def tag(self, name, by="CI", check=True):
        self.do(by, {"kind": "TAG_OBSERVED", "name": name})
        return self.do("Head", {"kind": "TAG_CHECK", "passed": True}) if check else None

    def test_a_new_exact_tag_that_ci_observed(self):
        self.assertEqual(self.row("v1.3.9"), 6)
        self.assertEqual(self.tag("v1.4.0"), 7)

    def test_an_rc_a_junk_an_old_one_and_one_the_head_observed_do_not(self):
        for name, by in (("v1.4.0-rc1", "CI"), ("v1.4.0rc1", "CI"), ("junk", "CI"), ("1.4", "CI"), ("v1.3.9", "CI"), ("v1.3.8", "CI"), ("v1.4.0", "Head")):
            self.row("v1.3.8", "v1.3.9")
            self.assertEqual(self.tag(name, by), 6, (name, by))

    def test_n1_an_rc_and_then_the_old_tag(self):
        for first in ("v1.4.0-rc1", "junk"):
            self.row("v1.3.9")
            self.tag(first)
            self.assertEqual(self.tag("v1.3.9"), 6, first)
            self.assertEqual(self.tag("v1.4.0"), 7)

    def test_n2_a_tag_seen_before_the_second_withdrawal(self):
        for checked in (True, False):
            self.row("v1.3.9")
            self.tag("v1.4.0", check=checked)
            self.do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})
            self.assertEqual(self.do("Head", {"kind": "TAG_CHECK", "passed": True}), 6, checked)
            self.assertEqual(self.tag("v1.4.0"), 6, checked)
            self.assertEqual(self.tag("v1.3.9"), 6)
            self.assertEqual(self.tag("v1.5.0"), 7)

    def test_the_head_first_and_then_ci(self):
        self.row("v1.3.9")
        self.assertEqual(self.tag("v1.4.0", "Head"), 6)
        self.assertEqual(self.tag("v1.4.0"), 7)

    def test_a_row_stored_before_the_names_were_kept(self):
        import json
        self.row("v1.3.9")
        st = json.loads(self.con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        st["context"]["done_withdrawn"].pop("seen")
        st["context"].pop("tags_seen", None)
        self.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        self.assertEqual(self.tag("v1.3.9"), 6)
        self.assertEqual(self.tag("v1.4.0"), 7)


if __name__ == "__main__":
    unittest.main()
