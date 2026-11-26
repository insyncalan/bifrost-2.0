"""25-11 14:02, the reader of R1b, R3, R5a, R6 and C3 (repairs of 2093d81, 4057393, 510a43a, f435cb0; ALAN 12:47). A real push from Ready to merge is a return also when a dirty state or a red of the new head was told before it; refused merges are counted whatever takes the row down between them; a dirty state told early of a head ends
the read that a pure push would carry, also when another word came after it (a clean one after it: the last told stands, as before); the waits at 3 and 4 end with a drift and with another PR, and the row says what it waits for when the scan is there; a stable test moves no imported row; the flaky line is of a row that waits for its merge;
a CHANGES told below In reads changes no line of the row."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

H3 = "c" * 40


def up(t, head):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})


def merge(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})


def state(t, word, **over):
    return t.refused("CI", {"kind": "MERGE_STATE", "state": word, **over})


def push(t, head=H2, size=9, **over):
    return t.refused("CI", {"kind": "NEW_COMMIT", "head": head, "size": size, **over})


class Counted(unittest.TestCase):
    def test_a_push_with_a_fact_of_its_head_told_before_it(self):
        facts = [lambda t, h: state(t, "dirty", head=h)] + [lambda t, h, k=k, n=n: t.refused("CI", {"kind": k, "name": n, "head": h, "cause": "x"}) for k in ("CHECK_RED", "CHECK_SKIPPED") for n in ("Scan", REQ[0])]
        for i, fact in enumerate(facts):
            t = XT(6)
            for n, head in enumerate((H2, H3), 1):
                fact(t, head)
                push(t, head)
                self.assertEqual(t.s["flags"].get("back_to_4_from_5"), n, (i, n))
                up(t, head)
            self.assertEqual(t.s["flags"]["escalated"]["role"], "Head", i)
            self.assertIsNotNone(merge(t, H3), i)

    def test_refused_merges_are_not_forgotten(self):
        downs = (lambda t: state(t, "dirty"), lambda t: t.do("CI", {"kind": "CHECK_RED", "name": "Scan", "head": H1, "cause": "x"}), lambda t: t.do("CI", {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": H1}),
                 lambda t: t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}))
        for i, down in enumerate(downs):
            for last in ("refused", "push"):
                t = XT(6)
                t.do("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"})
                down(t)
                self.assertLess(t.stage, 5)
                up(t, H1)
                self.assertEqual(t.stage, 5, i)
                if last == "refused":
                    t.do("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"})
                    self.assertIsNotNone(merge(t, H1), (i, last))
                else:
                    push(t)
                    self.assertEqual(t.s["flags"]["back_to_4_from_5"], 2, i)
                    up(t, H2)
                    self.assertIsNotNone(merge(t, H2), (i, last))

    def test_held_already_stays_held_through_a_dirty_state(self):
        for first in ("push", "refused"):
            t = XT(6)
            if first == "push":
                push(t)
                up(t, H2)
            head = H2 if first == "push" else H1
            if first == "refused":
                t.do("Head", {"kind": "MERGE_REFUSED", "head": head, "reason": "r"})
            t.do("Head", {"kind": "MERGE_REFUSED", "head": head, "reason": "r"})
            self.assertIsNotNone(merge(t, head), first)
            state(t, "dirty")
            up(t, head)
            self.assertIsNotNone(merge(t, head), first)

    def test_one_refused_merge_and_a_dirty_state_are_one(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"})
        state(t, "dirty")
        up(t, H1)
        self.assertIsNone(merge(t, H1))

    def test_no_refused_merge_no_count(self):
        t = XT(6)
        for _ in range(3):
            state(t, "dirty")
            up(t, H1)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])
        self.assertIsNone(merge(t, H1))


class Early(unittest.TestCase):
    def test_dirty_then_another_word(self):
        for words in (("dirty", "behind"), ("dirty", "unknown", "blocked"), ("behind", "dirty", "behind"), ("clean", "dirty", "behind")):
            for heads in ((H2,), (H2[:9], H2)):
                t = XT(6)
                for i, w in enumerate(words):
                    state(t, w, head=heads[i % len(heads)])
                push(t, pure_merge_of_main=True)
                self.assertIsNone(t.s["read"], (words, heads))
                state(t, "clean")
                self.assertIsNotNone(merge(t, H2), (words, heads))

    def test_the_last_told_clean_and_no_dirty_at_all(self):
        for words, kept in ((("dirty", "clean"), True), (("behind", "blocked"), True), (("dirty", "clean", "behind"), True), (("dirty", "clean", "dirty", "behind"), False)):
            t = XT(6)
            for w in words:
                state(t, w, head=H2)
            push(t, pure_merge_of_main=True)
            self.assertEqual(bool(t.s["read"]), kept, words)


class Waits(unittest.TestCase):
    def test_a_drift_ends_the_wait_at_3(self):
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED"})
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"})
        push(t)
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (3, H2))
        t.do("CI", {"kind": "DRIFT_DETECTED"})
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (2, None))
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertEqual(t.stage, 2)

    def test_another_pr_waits_for_nothing_of_the_one_before(self):
        for size in (9, 900):
            t = XT(7)
            t.do("CI", {"kind": "PR_REVERTED"})
            push(t)
            self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H2))
            self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": size}))
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            self.assertEqual((t.stage, t.s["new_head_at_5"], t.s.get("new_head_at_3")), (2, None, None), size)

    def test_another_pr_after_the_wait_at_3(self):
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED"})
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"})
        push(t)
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (3, H2))
        self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}))
        t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (2, None))

    def test_what_it_waits_for_when_the_scan_is_there(self):
        t = XT(3)
        push(t)
        self.assertEqual(t.s["blocked_by"], "scan missing on the new head")
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["last_void"]), (3, f"{REQ[0]} is missing", None))


class Others(unittest.TestCase):
    def test_a_stable_test_moves_no_imported_row(self):
        for stage in range(0, 9):
            con = db.migrate(db.connect())
            importer.import_rows(con, [{"row": 7, "stage": stage, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5, "tagged": stage == 8}], "f.json", 1_700_000_000, XE)
            was = view(ledger.load_state(con, "7"))
            for n, kind in enumerate(("NAMED_TEST_FLAKY", "NAMED_TEST_STABLE")):
                r = ledger.submit(con, {"ticket": "7", "event": {"kind": kind, "test": "t::a"}, "signed_by": "CI", "order_ref": f"o{n}", "ts": 1_700_000_100 + n}, XE)
                self.assertEqual(r["status"], "accepted", (stage, kind, r))
            s = view(ledger.load_state(con, "7"))
            self.assertEqual((s["stage"], s["legacy"], s["blocked_points"]), (was["stage"], was["legacy"], []), stage)

    def test_the_flaky_line_is_of_a_row_that_waits_for_its_merge(self):
        for step, said in ((3, True), (6, True), (7, False), (8, False)):
            t = XT(step)
            t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "t::a"})
            self.assertEqual("flaky" in scheduler.state_line("T", t.s, t.ts + 7200), said, step)

    def test_a_changes_below_in_reads_changes_no_line(self):
        t = XT(6)
        for head in (H2, H1):
            push(t, head)
            up(t, head)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]})
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        push(t, H1, 900)
        stage, why = t.stage, t.s["blocked_by"]
        self.assertEqual(stage, 3)
        self.assertIsNone(t.refused("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}))
        self.assertEqual((t.stage, t.s["blocked_by"]), (stage, why))
        self.assertTrue(t.s["loops"]["4"]["escalated"])

    def test_live_and_rebuilt_repairs_r(self):
        t = L(6)
        for by, ev in (("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2}), ("CI", {"kind": "MERGE_STATE", "state": "behind", "head": H2}), ("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"}),
                       ("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9}), ("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 9})):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
