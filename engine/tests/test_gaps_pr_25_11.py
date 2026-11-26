"""25-11, the gaps "pr", "flaky" and "merge" of the list on 4a2ae7b: one-place changes of core.mjs that no test noticed. Asked here: who built or fixed an earlier PR of the row never reads the same change (READ.json:132), also by a head of few letters, a head
told by its first letters, or a head that was pushed away; a PR of a row stored by older code (an imported merge: no list of builders, no past); a new PR takes no evidence of the one before it (a part, a reverted merge); the words of a flaky test and of what MERGED
refuses beside the evidence; an old log's merge folds."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, H3, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
CLOSED = {"kind": "PR_CLOSED_UNMERGED"}
COVERED = {p: "Covered" for p in POINTS}
FLAKY = "a named test is flaky (%s)"
OWN = "the read is by one who built, fixed or wrote this change: a different reader reads it"


def opened(pr, head, size=9):
    return ("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": size})


def builder(name):
    return ("Head", {"kind": "BUILDER_ASSIGNED", "builder": name, "points_hash": "v1"})


def pushed(head):
    return ("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9})


def evidence(head, reader="reader-1"):
    return ([("map", "FDE", {"kind": "MAP_DRAFTED", "points": COVERED}), ("scan", "CI", {"kind": "CI_SCAN_GREEN", "head": head})] + [("checks", "CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in REQ]
            + [("read", "FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)}), ("checks", "CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": head}), ("state", "CI", {"kind": "MERGE_STATE", "state": "clean"})])


def fold(t, by, ev):
    t.ts += 60
    t._st = t.E.decide(t._st, by, ev, t.ts, fold=True)
    return t.s


def reads(t, head, actor):
    """The row is taken to In reads on this head and `actor` gives the read: None, or why not."""
    for what, by, ev in evidence(head):
        if what == "read":
            assert t.stage == 4, t.s["blocked_by"]
            return t.refused("FDE", dict(ev, actor=actor))
        t.do(by, ev)


def stored(t, *drop):
    """The row as older code stored it: its PR without these."""
    t._st = json.loads(json.dumps(t._st))
    for k in drop:
        del t._st["context"]["pr"][k]
    return t


class WhoBuilt(unittest.TestCase):
    def two(self, first, more, second):
        """fde-9 opens PR 2100 at `first`, fde-8 takes the row over (no push told), the PR closes; fde-7 opens PR 2101 at `second`."""
        t = XT(2)
        for by, ev in [opened(2100, first), *more, builder("fde-8"), ("CI", dict(CLOSED)), builder("fde-7"), opened(2101, second)]:
            t.do(by, ev)
        return t

    def test_the_same_head_is_the_same_change(self):
        for first, more, second in ((H1, [], H1), ("abc12", [], "abc12"), (H1[:8], [], H1), (H1, [], H1[:8]), (H1, [pushed(H2), pushed(H3)], H1), (H1, [pushed(H2), pushed(H3)], H2)):
            self.assertIn("builder of this change", reads(self.two(first, more, second), second, "fde-8") or "", (first, more, second))
        for first, more, second in ((H1, [], H2), ("abc12", [], "abc1"), (H1, [], "d" * 40)):      # another change: who did not push to the first one reads it
            self.assertIsNone(reads(self.two(first, more, second), second, "fde-8"), (first, more, second))

    def test_each_head_and_each_name_once(self):
        """Pushed away and back, the PR told open again and again: the row keeps a head and a name once."""
        t = XT(3)
        for h in (H2, H1, H2, H3):
            t.do(*pushed(h))
        self.assertEqual(sorted(t.s["pr"]["heads"]), [H1, H2])
        for _ in range(2):
            for by, ev in [("CI", dict(CLOSED)), builder("fde-9"), opened(2100, H3)]:
                t.do(by, ev)
        self.assertEqual([(sorted(x["heads"]), x["who"], x["pushed"]) for x in t.s["pr"]["past"]], [([H1, H2, H3], ["fde-9"], ["fde-9"])])

    def test_no_builder_is_no_name(self):
        t = XT(3)
        t.do("Head", {"kind": "BUILDER_RELEASED", "reason": "x"})
        self.assertIsNone(t.s["builder"])
        t.do(*builder("fde-8"))
        self.assertEqual(t.s["pr"]["builders"], ["fde-9", "fde-8"])

    def test_a_row_stored_before_the_lists(self):
        for drop in (("past",), ("builders",), ("past", "builders"), ("past", "builders", "pushed")):
            self.assertIsNone(reads(stored(XT(3), *drop), H1, "reader-1"), drop)
            t = stored(XT(3), *drop)
            t.do("CI", dict(CLOSED))
            stored(t, *[k for k in drop if k in t.s["pr"]])
            t.do(*opened(2101, H2))
            self.assertEqual([x["number"] for x in t.s["pr"]["past"]], [2100], drop)
            self.assertIsNone(reads(t, H2, "reader-1"), drop)

    def test_an_imported_merge_that_is_reverted(self):
        """MERGE_FACT_IMPORTED stores a PR with no list. The merge is taken back: the PR is read again, or another one takes its place."""
        for another in (True, False):
            t = XT()
            t._st = None
            for by, ev in [("Head", {"kind": "CREATED", "hash": "legacy", "points": []}), ("Head", {"kind": "MIGRATED", "row": "R1", "legacy": {"stage": 7}, "source": "s"}), ("Head", {"kind": "MERGE_FACT_IMPORTED", "source": "s", "pr": 5}),
                           ("CI", {"kind": "PR_REVERTED"}), ("FDE", {"kind": "BODY_EDITED", "hash": "v1", "points": list(POINTS)}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}),
                           ("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}), builder("fde-9"), opened(2101, H1) if another else pushed(H1)]:
                t.do(by, ev)
            self.assertIsNone(reads(t, H1, "reader-1"), another)


class NewPr(unittest.TestCase):
    """Nothing given on the PR before counts for the next one, also at the same head."""

    def next_pr(self, how):
        t = XT(2)
        if how == "a part":
            t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T-next"})
        t.do(*opened(2100, H1, 500))
        t.do("FDE", {"kind": "SIZE_REASON", "reason": "one move"})
        for _, by, ev in evidence(H1):
            t.do(by, ev)
        t.do("Head", dict(MERGE))
        if how == "a revert":
            t.do("CI", {"kind": "PR_REVERTED"})
        t.do(*opened(2101, H1, 500))
        return t

    def test_every_piece_is_owed_again(self):
        steps = evidence(H1)
        for how in ("a part", "a revert"):
            for left in (None, "reason", "map", "scan", "checks", "read", "state"):
                t = self.next_pr(how)
                for what, by, ev in [("reason", "FDE", {"kind": "SIZE_REASON", "reason": "one move"}), *steps]:
                    if what != left:
                        t.refused(by, ev)
                self.assertEqual(t.refused("Head", dict(MERGE)) is None, left is None, (how, left))

    def test_the_gate_of_the_checks_is_not_passed_by_the_pr_before(self):
        for how in ("a part", "a revert"):
            t = self.next_pr(how)
            t.do("FDE", {"kind": "SIZE_REASON", "reason": "one move"})
            for what, by, ev in evidence(H1):
                if what in ("map", "scan"):
                    t.do(by, ev)
            self.assertIn("needs stage 4", t.refused("FDE", evidence(H1)[-3][2]) or "", how)


class Flaky(unittest.TestCase):
    def text(self, *tests, old=()):
        t = XT(6)
        for x in tests:
            t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": x})
        for x in old:
            fold(t, "CI", {"kind": "NAMED_TEST_FLAKY", "test": x})
        self.assertEqual(t.refused("Head", dict(MERGE)), "merge refused: " + t.s["blocked_by"])
        return t.s["blocked_by"]

    def test_the_names_are_told(self):
        for tests, old, want in ((["a"], [], "a"), (["a", "b"], [], "a, b"), (["n" * 100], [], "n" * 100), (["n" * 120], [], "n" * 120), (["n" * 1000], [], "n" * 120), (["\U0001f600" * 130], [], "\U0001f600" * 120),
                                 ([], [5], "?"), ([], [5, {"a": 1}, [2]], "?"), (["a"], [5, None], "a, ?")):      # stored by older code: no text, its name is not known; a name is told once
            self.assertEqual(self.text(*tests, old=old), FLAKY % want, (tests, old))


class WhatMergedRefuses(unittest.TestCase):
    def test_a_pr_of_no_lines_has_its_size(self):
        t = XT(6, size=0)
        self.assertIsNone(t.s["blocked_by"])
        self.assertIsNone(t.refused("Head", dict(MERGE)))
        t = XT(6, size=None)
        self.assertIn("size is not checked", t.s["blocked_by"])

    def test_every_reason_is_told(self):
        """The row says what MERGED refuses: the second and the third reason too."""
        t = XT(6)
        t.do(*builder("@reader-1"))
        self.assertEqual(t.s["blocked_by"], OWN)
        t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "x"})
        self.assertEqual(t.s["blocked_by"], OWN + "; " + FLAKY % "x")

    def test_between_the_parts_there_is_no_pr_to_merge(self):
        t = XT(7, parts=(1, 2))
        was = t.s["blocked_by"]
        self.assertTrue(was.startswith("PARTIAL 1 of 2"))
        t.do(*builder("reader-1"))
        self.assertEqual(t.s["blocked_by"], was)
        t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "x"})
        self.assertEqual(t.s["blocked_by"], was)
        t.do(*opened(2101, H2))
        self.assertIn(FLAKY % "x", t.s["blocked_by"])


class AnOldLog(unittest.TestCase):
    def test_what_the_door_refuses_since_folds(self):
        for what, steps in (("own", [builder("@reader-1")]), ("flaky", [("CI", {"kind": "NAMED_TEST_FLAKY", "test": "x"})]), ("odd", [("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": "#2100"})]),
                            ("amendment", [("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"}), ("Head", {"kind": "REOPEN", "refused_amendments": ["v9"]})])):
            t = XT(5 if what == "odd" else 6)
            for by, ev in [("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})] + steps:
                fold(t, by, ev)
            self.assertIn("merge refused", t.refused("Head", dict(MERGE)) or "", what)
            self.assertEqual(fold(t, "Head", dict(MERGE))["pr"]["state"], "merged", what)

    def test_a_merge_past_the_parts_counts(self):
        """The door refuses it (the parts were named down to the merged ones while a PR is open); a log that has it folds."""
        t = XT(7, parts=(1, 2))
        t.do(*opened(2101, H2))
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        for _, by, ev in evidence(H2):
            t.do(by, ev)
        m = dict(MERGE, head=H2)
        self.assertIn("merge refused", t.refused("Head", m) or "")
        s = fold(t, "Head", m)
        self.assertEqual((s["pr"]["state"], s["merged"]["pr"], len(s["parts"]["merged"])), ("merged", 2101, 2))


if __name__ == "__main__":
    unittest.main()
