"""25-11 08:21 and 08:22, the Head (M20205, M20221), PROVISIONAL: at a reopening what came while the row was closed lands IN THE ORDER IT WAS TOLD, a revert and a wrong tag (recorded as an alarm) and the refused ones alike; and a drift told after a revert counts,
at a reopening and, ALAN 08:54 (35: B, FINAL, in place of M20017 for that case), on an open row: it takes map, scan, checks and the read; the PR stays as it is. It repairs a regression of e07008c: the revert landed first, so a drift told before it was refused and the same head merged after a new read (Lang, M20216).
How: the ledger lands them all as events of their own, in order; the REOPEN says so (`lands`, only the ledger writes it). An old log, and an engine asked without the ledger, land the alarm inside the REOPEN as before."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

DRIFT, REVERT, WRONG = {"kind": "DRIFT_DETECTED"}, {"kind": "PR_REVERTED"}, {"kind": "WRONG_TAG"}
EDIT, RED = {"kind": "BODY_EDITED", "hash": "v2"}, {"kind": "CHECK_RED", "name": "Tests passed", "head": H1, "cause": "x"}
BY = {"DRIFT_DETECTED": "CI", "PR_REVERTED": "CI", "WRONG_TAG": "CI", "BODY_EDITED": "FDE", "CHECK_RED": "CI", "PARTS_SET": "Head", "NEW_COMMIT": "CI", "MERGE_STATE": "CI", "SCOPE_CHANGE": "Head"}
KEEP = ("stage", "merged", "pr", "parts", "done", "tag", "map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "closed", "late_alarm", "edit_alarm", "body_hash", "lint", "builder")


def kinds(t):
    return [json.loads(r[0])["kind"] for r in t.con.execute("SELECT event FROM events ORDER BY seq")]


def merged_again(t):
    t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40})


class Order(unittest.TestCase):
    def told(self, step, events, opened="REOPEN"):
        t = L(step)
        self.assertIsNone(t.do("Head", dict(CLOSE)) if opened == "REOPEN" else t.do("CI", OBS(t, "closed")))
        for ev in events:
            t.do(BY[ev["kind"]], dict(ev))
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}) if opened == "REOPEN" else t.do("CI", OBS(t, "open")))
        self.assertIsNone(t.s["closed"])
        return t

    def twin(self, step, events):
        u = L(step)
        for ev in events:
            u.do(BY[ev["kind"]], dict(ev))
        return u

    def test_the_hole_a_drift_and_then_a_revert(self):
        for step in (7, 8):
            for opened in ("REOPEN",) if step == 7 else ("REOPEN", "look"):
                for drift in (DRIFT, dict(DRIFT, pr=2100)):
                    t = self.told(step, (drift, REVERT), opened)
                    self.assertEqual((t.s["stage"], t.s["pr"]["state"], t.s["map"], t.s["ci_scan"], t.s["checks"]), (2, "closed", None, None, {}), (step, opened))
                    self.assertEqual(bool(t.s["late_alarm"]), opened == "look")                      # (a look lands no alarm: ruling c, 10:29; the drift was refused, so it lands)
                    self.assertIsNotNone(merged_again(t))
                    self.assertTrue(t.rebuilt_equal())

    def taken(self, t, what):
        self.assertEqual((t.s["stage"], t.s["pr"]["state"], t.s["pr"]["number"], t.s["map"], t.s["ci_scan"], t.s["checks"], t.s["pt_ok"], t.s["read"], t.s["merge_state"]), (2, "open", 2100, None, None, {}, None, None, None), what)
        self.assertIsNotNone(merged_again(t), what)
        self.assertTrue(t.rebuilt_equal())

    def test_a_drift_told_after_a_revert_counts_at_a_reopening_and_on_an_open_row(self):                # (ALAN 08:54, 35: B, FINAL: it takes map, scan and checks, then a new read is needed)
        for step in (7, 8):
            for drift in (DRIFT, dict(DRIFT, pr=2100), dict(DRIFT, pr="2100")):
                self.taken(self.told(step, (REVERT, drift)), (step, "reopened"))
                self.taken(self.twin(step, (REVERT, drift)), (step, "open"))
                t = L(step)                                                                          # reverted before the close, the drift refused meanwhile: as on the open row
                t.do("CI", dict(REVERT))
                t.do("Head", dict(CLOSE))
                t.do("CI", dict(drift))
                t.do("Head", {"kind": "REOPEN"})
                self.taken(t, (step, "reverted before the close"))

    def test_a_read_given_after_the_revert_goes_with_it(self):
        t = self.twin(7, (REVERT,))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(t.do("CI", dict(DRIFT)))
        self.taken(t, "read")
        u = self.twin(7, (REVERT,))                                                                     # the PR is closed since: nothing more to take
        u.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIn("nothing is merged", u.do("CI", dict(DRIFT)) or "")

    def test_the_way_on_after_it(self):
        from xhelpers import REQ
        for new in (False, True):
            t = self.twin(7, (REVERT, DRIFT))
            head = H2 if new else H1
            if new:
                self.assertIsNone(t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}))
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
            for n in (*REQ, "Scan"):
                t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
            self.assertIsNotNone(t.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40}))
            t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIsNone(t.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40}), new)
            self.assertIn("nothing is merged", L(6).do("CI", dict(DRIFT)) or "")

    def test_not_one_of_another_pr_and_not_on_a_row_whose_merge_was_not_reverted(self):
        t = self.told(7, (REVERT, dict(DRIFT, pr=9)))
        self.assertEqual((t.s["stage"], t.s["pr"]["state"], bool(t.s["map"])), (4, "open", True))
        u = self.twin(7, (REVERT,))
        self.assertIsNotNone(u.do("CI", dict(DRIFT, pr=9)))
        self.assertEqual(u.s["stage"], 4)
        v = self.told(6, (DRIFT,))                                                                      # an unmerged row: nothing new (M20017)
        self.assertEqual((v.s["stage"], v.s["pr"]["state"]), (5, "open"))
        w = self.twin(7, (REVERT,))                                                                     # another PR since the revert: the drift is not about it
        self.assertIsNone(w.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}))
        self.assertIn("nothing is merged", w.do("CI", dict(DRIFT)) or "")

    def test_the_rest_lands_as_on_the_open_row_in_the_order_told(self):
        two = {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}
        for events in ((EDIT, REVERT), (REVERT, EDIT), (RED, REVERT), (REVERT, RED), (REVERT, {"kind": "NEW_COMMIT", "head": H2, "size": 9}), ({"kind": "NEW_COMMIT", "head": H2, "size": 9}, REVERT),
                       ({"kind": "MERGE_STATE", "state": "dirty"}, REVERT), (two, REVERT), (REVERT, two), (EDIT, WRONG), (WRONG, EDIT), (WRONG, REVERT), (REVERT, WRONG), (EDIT, REVERT, RED), (REVERT, EDIT, WRONG, RED), (REVERT,), (WRONG,), (EDIT,)):
            for step in (7, 8):
                t, u = self.told(step, events), self.twin(step, events)
                a, b = ({k: x.s.get(k) for k in KEEP} for x in (t, u))
                for x in (a, b):
                    (x["edit_alarm"] or {}).pop("since", None)
                if step == 8 and a["tag"] and b["tag"] and not b["tag"].get("wrong"):                  # (Q1: the reopening takes the tag check, and only that)
                    # moved with 2.10 (Jarvis 26-11 08:38; 09:21 (a)): was self.assertEqual((a["tag"].pop("verified"), b["tag"].pop("verified")), (None, True))
                    # 08:38: on the open twin a body edit clears the tag check too (the tag evidence), so the twin's is None when the events hold EDIT
                    self.assertEqual((a["tag"].pop("verified"), b["tag"].pop("verified")), (None, None if EDIT in events else True), [e["kind"] for e in events])
                self.assertEqual(a, b, (step, [e["kind"] for e in events]))
                self.assertTrue(t.rebuilt_equal())

    def test_nobody_types_the_note(self):
        t = L(6)
        self.assertIn("nothing is merged", t.do("CI", dict(DRIFT, lands="ledger")) or "")
        for kind, ev in (("FDE", {"kind": "HEADER_EDITED", "lands": "ledger"}), ("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "lands": "ledger", "refused_amendments": ["v9"]})):
            self.assertIsNone(t.do(kind, ev))
        self.assertNotIn('"lands"', "".join(r[0] for r in t.con.execute("SELECT event FROM events")))
        for typed in ("none", "x"):                                                                    # nor on the event that opens the row: the revert lands all the same (each value on a freshly closed row, C6)
            u = L(7)
            u.do("Head", dict(CLOSE))
            u.do("CI", dict(REVERT, lands="ledger"))
            self.assertIsNotNone(u.s["closed"], typed)
            self.assertIsNone(u.do("Head", {"kind": "REOPEN", "lands": typed}), typed)
            self.assertIsNone(u.s["closed"], typed)
            self.assertEqual((u.s["merged"], u.s["late_alarm"]), (None, None), typed)
            ev = [json.loads(r[0]) for r in u.con.execute("SELECT event FROM events ORDER BY seq")]
            self.assertEqual([(e["kind"], e.get("lands")) for e in ev[-3:]], [("PR_REVERTED", None), ("REOPEN", "ledger"), ("PR_REVERTED", None)], typed)
            self.assertTrue(u.rebuilt_equal(), typed)

    def test_only_what_needs_it_carries_the_note(self):
        t = self.told(7, (REVERT, EDIT, DRIFT))
        notes = {e["kind"]: e.get("lands") for e in (json.loads(r[0]) for r in t.con.execute("SELECT event FROM events ORDER BY seq"))}
        self.assertEqual((notes["REOPEN"], notes["BODY_EDITED"], notes["DRIFT_DETECTED"]), ("ledger", None, None))
        t = self.told(7, (EDIT,))
        self.assertNotIn('"lands"', "".join(r[0] for r in t.con.execute("SELECT event FROM events")))

    def test_they_are_events_of_their_own_in_order(self):
        t = self.told(8, (EDIT, WRONG, REVERT))
        self.assertEqual(kinds(t)[-6:], ["WRONG_TAG", "PR_REVERTED", "REOPEN", "BODY_EDITED", "WRONG_TAG", "PR_REVERTED"])
        ev = [json.loads(r[0]) for r in t.con.execute("SELECT event FROM events ORDER BY seq")]
        self.assertEqual([e.get("lands") for e in ev[-4:]], ["ledger", None, None, None])

    def test_once_over_several_closes_and_a_retry(self):
        t = self.told(7, (REVERT,))
        n = len(kinds(t))
        self.assertIsNone(merged_again(t))
        for _ in (1, 2):
            t.do("Head", dict(CLOSE))
            t.do("Head", {"kind": "REOPEN"})
            self.assertIsNotNone(t.s["merged"])
        self.assertEqual(kinds(t).count("PR_REVERTED"), 2)                                              # told, and landed once
        self.assertEqual(len(kinds(t)), n + 3 + 4)
        t.do("Head", dict(CLOSE))
        t.do("CI", dict(REVERT))
        t.do("CI", dict(DRIFT))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["merged"], t.s["map"], t.s["stage"]), (None, None, 2))
        self.assertTrue(t.rebuilt_equal())

    def test_a_landed_drift_lands_once(self):
        t = L(7)
        t.do("Head", dict(CLOSE))
        t.do("CI", dict(REVERT))
        env = {"ticket": "T", "event": dict(DRIFT), "signed_by": "CI", "order_ref": "same", "ts": t.ts + 60}
        for _ in (1, 2):
            self.assertEqual(ledger.submit(t.con, env, XE)["status"], "rejected")
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(kinds(t).count("DRIFT_DETECTED"), 1)
        self.assertEqual(ledger.submit(t.con, dict(env, ts=t.ts + 60), XE)["status"], "duplicate")
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(kinds(t).count("DRIFT_DETECTED"), 1)

    def test_a_look_that_does_not_open_the_row_says_nothing(self):
        t = L(7)
        t.do("Head", dict(CLOSE))
        t.do("CI", dict(REVERT))
        t.do("CI", OBS(t, "open"))
        self.assertIsNotNone(t.s["closed"])
        self.assertEqual(kinds(t).count("PR_REVERTED"), 1)
        self.assertNotIn("lands", json.loads(t.con.execute("SELECT event FROM events ORDER BY seq DESC LIMIT 1").fetchone()[0]))

    def test_an_old_log_and_the_engine_alone_land_the_alarm_in_the_reopen(self):
        t = XT(7)
        t.do("Head", dict(CLOSE))
        t.do("CI", dict(REVERT))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["merged"], t.stage, t.s["late_alarm"]), (None, 4, None))


if __name__ == "__main__":
    unittest.main()
