"""25-11 05:2x: a third reader's findings on 0083983 (next16): 2 an early merge state is the last one told, in the store too; 3 the CHANGES count of an open part outlives a hold; 4 REVIEW_CHANGES on a held stamped row is
refused, not swallowed; 5 a merge state stored by 7a83c55; 6 a name in other letters in an old log folds; 8 an old build log of a held row folds; 9 a bad state in an envelope is rejected; 12 a wrong tag's passed check ends no withdrawal;
13 a tag check at PARTIAL; 14 numbers too long; 15 a look's own fields only; 16 early facts do not depend on the order of the keys; 19 the size at PR_OPENED. Through the ledger, not the memory.
7 (a red told early of an old text) is put back as it was before: it counts, the safe side, until it is ruled. LIMIT: 11, 17, 18, 20 are not built (readings or other rulings)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, envelope, importer, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

HOLD = {"kind": "SET_HOLD", "why": "w", "release_condition": "x"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "r"}
PURE = {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True}
MAP = {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}


class L:
    """A row driven through the ledger (every state stored and read back)."""

    def __init__(self, step, **kw):
        t = XT(step, **kw)
        self.con, self.n, self.ts = db.migrate(db.connect()), 0, t.ts
        for by, ev, ts in t.log:
            self.ts = ts - 60
            assert self.do(by, ev) is None

    def do(self, by, ev):
        self.n, self.ts = self.n + 1, self.ts + 60
        r = ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.n}", "ts": self.ts}, XE)
        return None if r["status"] == "accepted" else r.get("reason", r["status"])

    @property
    def s(self):
        return view(ledger.load_state(self.con, "T"))

    @property
    def stage(self):
        return self.s["stage"]

    def merged(self, head):
        return self.do("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40}) is None

    def rebuilt_equal(self):
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, XE)
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] == was


def evidence(t, head, reader="r9"):
    for by, ev in [("CI", {"kind": "CI_SCAN_GREEN", "head": head})] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")] + [
            ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.do(by, ev)


class EarlyFacts(unittest.TestCase):
    def test_2_the_last_one_told_stands_whatever_the_order_of_the_keys(self):
        digits = "1" * 40
        for told, ok in (((H2, "clean", H2[:7], "dirty"), False), ((H2[:7], "dirty", H2, "clean"), True), ((H2, "dirty", H2[:7], "clean"), True), ((H2[:7], "clean", H2, "dirty"), False),
                         ((H2, "dirty", H2[:7], "clean", H2, "dirty"), False), ((H2[:7], "dirty", H2, "dirty", H2[:7], "clean"), True)):
            for head in (H2, digits):
                t = L(6)
                pairs = list(zip(told[0::2], told[1::2]))
                for h, st in pairs:
                    t.do("CI", {"kind": "MERGE_STATE", "state": st, "head": h.replace(H2[0], head[0]) if head != H2 else h})
                t.do("CI", dict(PURE, head=head))
                self.assertEqual(t.merged(head), ok, (told, head[:2]))
                self.assertTrue(t.rebuilt_equal(), (told, head[:2]))

    def test_5_a_merge_state_stored_by_7a83c55_is_read(self):
        t = XT(6)
        t._st["context"]["early_merge"] = {"head": H2, "state": "dirty"}
        t.do("CI", dict(PURE))
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "m" * 40}))

    def test_16_several_early_reds_give_the_same_row_live_and_rebuilt(self):
        for names in ((REQ[0], "Scan"), ("Scan", REQ[0]), (REQ[1], REQ[0], "Scan"), ("Scan", REQ[2], REQ[1])):
            t = L(6)
            for n in names:
                t.do("CI", {"kind": "CHECK_RED", "name": n, "head": H2})
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2})
            t.do("CI", dict(PURE))
            self.assertTrue(t.rebuilt_equal(), names)

    def test_7_an_early_red_outlives_a_body_edit(self):
        t = L(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2})
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        for by, ev in (("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"}), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v2"}), ("FDE", dict(MAP))):
            t.do(by, ev)
        evidence(t, H1)
        t.do("CI", dict(PURE))
        self.assertFalse(t.merged(H2))


class Held(unittest.TestCase):
    def part(self):
        t = L(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9})
        t.do("FDE", dict(MAP))
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        for n in REQ:
            t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H2})
        return t

    def test_3_the_count_of_the_open_part_outlives_a_hold(self):
        t = self.part()
        ch = {"kind": "READ_CHANGES", "head": H2, "points": ["AP1"]}
        t.do("FDE", dict(ch, actor="r1"))
        t.do("Head", dict(HOLD))
        t.do("Head", {"kind": "BY_EYE_NOTE", "point": "AP1"})
        self.assertEqual(t.s["loops"]["4"]["attempts"], {"_": 1})
        t.do("Head", dict(CLEAR))
        t.do("FDE", dict(ch, actor="r2"))
        self.assertEqual((t.stage, t.s["loops"]["4"]["escalated"]["to"]), (5, "wanda"))

    def test_3_two_rounds_under_the_hold(self):
        t = self.part()
        t.do("Head", dict(HOLD))
        for n in (1, 2):
            self.assertIsNone(t.do("FDE", {"kind": "READ_CHANGES", "head": H2, "points": ["AP1"], "actor": f"r{n}"}))
        self.assertEqual(t.s["loops"]["4"]["escalated"]["to"], "wanda")

    def test_4_a_review_correction_of_a_held_stamped_row_is_refused_and_the_count_stays(self):
        t = L(0)
        t.do("FDE", {"kind": "REVIEW_CHANGES"})
        t.do("Head", dict(HOLD))
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})
        self.assertIsNotNone(t.do("FDE", {"kind": "REVIEW_CHANGES"}))

    def test_8_an_old_build_log_of_a_held_row_folds(self):
        t = XT(1)
        t.do("Head", dict(HOLD))
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        log = {"kind": "BUILD_LOG", "branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}
        st = XE.decide(t._st, "CI", dict(log), t.ts + 60, fold=True)
        self.assertEqual(len(view(st)["build_logs"]), 1)
        self.assertIsNotNone(t.refused("CI", dict(log)))


class OldLogs(unittest.TestCase):
    def test_6_a_name_in_other_letters_that_was_accepted_folds(self):
        t = XT(0)
        st = XE.decide(t._st, "FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "PM-1", "lint_ok": True}, t.ts + 60, fold=True)
        self.assertEqual(view(st)["lint"]["review_actor"], "PM-1")
        self.assertIsNotNone(t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "PM-1", "lint_ok": True}))

    def test_9_a_bad_state_in_an_envelope_is_rejected_and_written(self):
        con = db.migrate(db.connect())
        for f in ("to_state", "from_state"):
            for v in ("S8", "x", 8, "S-1"):
                st, _ = envelope.submit(con, {"ticket": "T", "event": {"kind": "X"}, "signed_by": "CI", "order_ref": f"{f}{v}", "ts": 5, f: v})
                self.assertEqual(st, "rejected", (f, v))
        self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], 8)
        self.assertEqual(envelope.submit(con, {"ticket": "T", "event": {"kind": "X"}, "signed_by": "CI", "order_ref": "ok", "ts": 5, "to_state": "S7"})[0], "accepted")


class Imports(unittest.TestCase):
    ROW = {"row": 9, "stage": 7, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "pr": 5}

    def test_12_a_passed_check_of_a_wrong_tag_ends_no_withdrawal(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [dict(self.ROW, stage=8, tagged=True)], "f.json", 1_700_000_000, XE)
        for n, (by, ev) in enumerate((("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"}), ("CI", {"kind": "WRONG_TAG"}), ("Head", {"kind": "TAG_CHECK", "passed": True}), ("Product Manager", {"kind": "DONE_CHECK", "head8": ""}))):
            ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{n}", "ts": 1_700_000_100 + n * 60}, XE)
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 6)

    def test_14_a_number_too_long_is_one_bad_row_and_a_pr_too_long_is_no_pr(self):
        good = dict(self.ROW, stage=2)
        for bad in ({"row": "9" * 5000}, {"row": "9" * 20}, {"row": 10 ** 30}):
            con = db.migrate(db.connect())
            got = importer.import_rows(con, [dict(self.ROW, **bad), good], "f.json", 1_700_000_000, XE)
            self.assertEqual((len(got["rejected"]), [r[0] for r in con.execute("SELECT ticket FROM tickets")]), (1, ["9"]), str(bad)[:40])
        for bad in ({"pr": "9" * 5000}, {"pr": "9" * 20}, {"pr": None, "prs": ["9" * 30]}):
            con = db.migrate(db.connect())
            got = importer.import_rows(con, [dict(self.ROW, row=8, **bad), good], "f.json", 1_700_000_000, XE)
            self.assertEqual((got["rejected"], [x[0] for x in got["no_full_evidence"]], con.execute("SELECT count(*) FROM tickets").fetchone()[0]), ([], ["8"], 2), str(bad)[:40])


class Tags(unittest.TestCase):
    def test_13_a_tag_check_waits_for_the_last_part_whatever_tag_an_old_log_left(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t._st = XE.decide(t._st, "CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}, t.ts + 60, fold=True)
        self.assertIn("part", t.refused("Head", {"kind": "TAG_CHECK", "passed": True}) or "")
        st = XE.decide(t._st, "Head", {"kind": "TAG_CHECK", "passed": True}, t.ts + 120, fold=True)
        self.assertTrue(view(st)["tag"]["verified"])


class Doors(unittest.TestCase):
    GOOD = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}

    def test_15_a_look_gives_its_own_fields_only(self):
        for extra in ({"head": ""}, {"name": 5}, {"points": "x"}, {"_fold": True}, {"kind": "MERGED"}):
            ev = scheduler.look_event(lambda _t: dict(self.GOOD, **extra), "T")
            t = XT(2)
            t.ts = t.s["stage_since"] + 7200
            self.assertIsNone(t.refused("CI", ev), extra)
            self.assertEqual(ev["kind"], "BUILD_LOG")
        ev = scheduler.look_event(lambda _t: {"taken": False, "reason": "﻿"}, "T")
        t = XT(2)
        self.assertIsNone(t.refused("CI", ev))

    def test_19_a_size_is_a_whole_number_of_lines(self):
        for v in ("abc", -5, {"a": 1}, 1.5, True):
            self.assertIsNotNone(XT(2).refused("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": v}), v)
        for v in (0, 7):
            self.assertIsNone(XT(2).refused("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": v}), v)
        self.assertIsNone(XT(2).refused("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1}))


if __name__ == "__main__":
    unittest.main()
