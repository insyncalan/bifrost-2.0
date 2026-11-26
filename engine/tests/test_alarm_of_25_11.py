"""25-11 12:38, the reader of ruling c (repairs of 2193d34 and e07008c's landing, M20417 and M20571, PROVISIONAL): an alarm of a closed row is of the PR it was told about and of its own event. A revert of one part settles no alarm of another; one whose PR is no more merged undoes no later merge;
the same second, or a row stored by 30e4585 to 6966e1d (one alarm, its newest kind with its first time), loses nothing; a tag told again by the name the row holds settles no alarm of it."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H2, POINTS, REQ, XE, XT  # noqa: E402

REVERT, WRONG, REOPEN = {"kind": "PR_REVERTED"}, {"kind": "WRONG_TAG"}, {"kind": "REOPEN"}
H3 = "c" * 40
DONE = ("Product Manager", {"kind": "DONE_CHECK", "head8": H2[:8], "acceptance_verified_sha": "m" * 40})


def evidence(t, head):
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


def merged(t, head):
    return t.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40})


def two():
    """2100 (H1) and 2200 (H2) merged, released."""
    t = L(7)
    t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
    t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
    evidence(t, H2)
    assert merged(t, H2) is None
    for by, ev in (DONE, ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True})):
        assert t.do(by, dict(ev)) is None, ev
    assert t.s["stage"] == 7
    return t


def looked(t, *late):
    t.do("CI", OBS(t, "closed"))
    for ev in late:
        assert t.do("CI", dict(ev)) is None
    t.do("CI", OBS(t, "open"))
    assert t.s["closed"] is None
    return t


def reopened(t):
    t.do("Head", dict(CLOSE))
    assert t.do("Head", dict(REOPEN)) is None
    return t


def parts(t):
    return [p["pr"] for p in t.s["parts"]["merged"]]


class OfItsPr(unittest.TestCase):
    def test_a_revert_of_one_part_settles_no_alarm_of_another(self):
        for named in ({"pr": 2200}, {}):                                                               # with no pr: the last merged one
            t = looked(two(), dict(REVERT, pr=2100))
            self.assertIsNone(t.do("CI", dict(REVERT, **named)))
            self.assertEqual((parts(t), len(t.s["late_alarm"]["events"])), ([2100], 1), named)
            t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIsNone(merged(t, H2))
            reopened(t)
            self.assertEqual((parts(t), t.s["late_alarm"]), ([2200], None), named)
            self.assertTrue(t.rebuilt_equal())

    def test_of_two_alarms_the_one_told_again_goes(self):
        for again, left in ((2200, 2100), (2100, 2200)):
            t = looked(two(), dict(REVERT, pr=2100), dict(REVERT, pr=2200))
            t.do("CI", dict(REVERT, pr=again))
            self.assertEqual([e["pr"] for e in t.s["late_alarm"]["events"]], [left])
            reopened(t)
            self.assertEqual((parts(t), t.s["merged"], t.s["late_alarm"]), ([], None, None))
            self.assertTrue(t.rebuilt_equal())

    def test_an_alarm_with_no_pr_is_of_the_last_merged_one(self):
        t = looked(two(), REVERT)
        t.do("CI", dict(REVERT, pr=2100))
        self.assertEqual((parts(t), len(t.s["late_alarm"]["events"])), ([2200], 1))
        reopened(t)
        self.assertEqual((parts(t), t.s["merged"]), ([], None))
        t = looked(two(), REVERT)
        t.do("CI", dict(REVERT, pr="2200"))                                                            # the same one, named as text
        self.assertEqual((parts(t), t.s["late_alarm"]), ([2100], None))

    def test_it_undoes_no_later_merge(self):
        for named in ({}, {"pr": 2100}):
            t = looked(L(8), dict(REVERT, **named))
            self.assertIsNone(t.do("CI", {"kind": "DRIFT_DETECTED"}))                                  # its merge is taken back another way; the Head stays told
            self.assertIsNotNone(t.s["late_alarm"], named)
            t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
            evidence(t, H3)
            self.assertIsNone(merged(t, H3))
            reopened(t)
            self.assertEqual((t.s["merged"]["pr"], t.s["stage"]), (2300, 6), named)
            self.assertTrue(t.rebuilt_equal())

    def test_the_machine_asked_alone_the_same(self):
        t = XT(8)
        for state in ("closed", None, "open"):
            t.do("CI", {"kind": "ISSUE_OBSERVED", "state": state, "seen_ts": t.ts + 60} if state else dict(REVERT))
        t.do("CI", {"kind": "DRIFT_DETECTED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
        evidence(t, H3)
        merged(t, H3)
        t.do("Head", dict(CLOSE))
        t.do("Head", dict(REOPEN))
        self.assertEqual((t.s["merged"]["pr"], t.s["late_alarm"]), (2300, None))

    def test_nor_does_one_whose_merge_went_while_it_was_kept_for_another(self):
        t = looked(two(), REVERT)                                                                      # of 2200
        t.do("CI", {"kind": "DRIFT_DETECTED", "pr": 2100})
        self.assertEqual((parts(t), len(t.s["late_alarm"]["events"])), ([2200], 1))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
        evidence(t, H3)
        self.assertIsNone(merged(t, H3))
        self.assertEqual(t.s["merged"]["pr"], 2300)
        reopened(t)                                                                                    # 2200 is reverted, 2300 (the last merged now) stays
        self.assertEqual((parts(t), t.s["merged"]["pr"]), ([2300], 2300))
        self.assertTrue(t.rebuilt_equal())


class OfItsEvent(unittest.TestCase):
    def test_in_one_second(self):
        t = L(8)
        t.do("CI", OBS(t, "closed"))
        ts = t.ts + 60
        for n, ev in enumerate((dict(REVERT), {**OBS(t, "open"), "seen_ts": ts}, dict(REVERT, pr=9))):
            r = ledger.submit(t.con, {"ticket": "T", "event": ev, "signed_by": "CI", "order_ref": f"s{n}", "ts": ts}, XE)
            self.assertEqual(r["status"], "accepted", (ev, r))
        t.ts = ts
        reopened(t)
        self.assertEqual((t.s["merged"], t.s["late_alarm"]), (None, None))
        self.assertTrue(t.rebuilt_equal())

    def test_a_row_stored_with_one_alarm_and_no_list(self):
        for order in ((WRONG, REVERT), (REVERT, WRONG)):
            t = L(8)
            t.do("Head", dict(CLOSE))
            first = None
            for ev in order:
                t.do("CI", dict(ev))
                first = first or t.ts
            st = ledger.load_state(t.con, "T")
            kind = order[-1]["kind"]
            st["context"]["late_alarm"] = {"text": f"{kind} on a closed row (withdrawn): reopen it or not", "to": "Head", "since": first}
            t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
            self.assertIsNone(t.do("Head", dict(REOPEN)))
            self.assertEqual((t.s["merged"] is None) if kind == "PR_REVERTED" else t.s["tag"]["wrong"], True, kind)

    def test_stored_with_a_list_by_kind_and_time(self):
        t = looked(L(8), REVERT)
        st = ledger.load_state(t.con, "T")
        for e in st["context"]["late_alarm"]["events"]:
            for k in ("n", "of"):
                e.pop(k, None)
        t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        t.do("CI", dict(REVERT, pr=9))
        reopened(t)
        self.assertEqual((t.s["merged"], t.s["late_alarm"]), (None, None))


class Tag(unittest.TestCase):
    def test_the_same_tag_told_again_settles_nothing(self):
        t = looked(L(8), WRONG)
        self.assertIsNone(t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}))
        self.assertIsNotNone(t.s["late_alarm"])
        self.assertIsNone(t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.4.0"}))
        self.assertIsNone(t.s["late_alarm"])


if __name__ == "__main__":
    unittest.main()
