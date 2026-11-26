"""Proposed box 6.8 (Phase 6; the Human 26-11 ~11:48 via Wanda WO-M23321: "we should not move tickets into Merge ready unless they are compliant").
No row enters stage 5 (Ready to merge) unless, on the EXACT head of its open PR: a READ APPROVE by a non-author reader, Tests passed green (success),
and every earlier gate (LINT, BUILDER, CI_SCAN, PT_MAP_CI) approved for that head. Otherwise the row stays below 5, and blocked_by names the missing piece.
Written against 5623055 with no code change: a failing case here is a finding, not a test to move. Scratch state only (in-memory sqlite for the fold)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.common import frozen_at  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

TESTS = "Tests passed"
OTHERS = [n for n in REQ if n != TESTS]
READ = {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}


def ready():
    """Everything compliant on H1, then the merge-time facts (Scan, a clean merge state): stage 5 with nothing left to wait for."""
    t = XT(4)
    t.do("FDE", dict(READ))
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


def at_pr_without_scan():
    """Stages 0 to 2 approved, a PR on H1 with its map: the scan not yet given."""
    t = XT(2)
    t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 100})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    return t


def folded(t):
    """The log of `t` through the Ledger's door, then rebuilt from the log (ledger.rebuild folds with fold=True): the row after the rebuild."""
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    _, again = ledger.rebuild(con, XE)
    (row,) = again
    s = view(json.loads(row["snapshot"]))
    assert frozen_at(s) is None, row["snapshot"][:300]
    return s


class Box68(unittest.TestCase):
    def outside(self, t, *words):
        """The row is not at 5 (nor above), and blocked_by names the missing piece (any one of `words`)."""
        got = (t.stage, t.s["blocked_by"])
        self.assertLess(t.stage, 5, f"entered stage 5 while not compliant: {got}")
        self.assertTrue(any(w in (t.s["blocked_by"] or "") for w in words), f"blocked_by does not name the missing piece {words}: {got}")

    def refused_read(self, t, ev=None):
        why = t.refused("FDE", dict(ev or READ))
        self.assertIsNotNone(why, f"the read was taken: {(t.stage, t.s['blocked_by'])}")
        return why

    # (a)
    def test_a_all_compliant_on_the_exact_head_enters_stage_5(self):
        t = XT(4)
        t.do("FDE", dict(READ))
        self.assertEqual(t.stage, 5, t.s["blocked_by"])
        t = ready()
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))

    # (b)
    def test_b_no_read(self):
        t = XT(4)
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.outside(t, "no read")

    # (c)
    def test_c_read_approve_on_another_head_the_head_moved_after_the_read(self):
        t = ready()
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 100})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.outside(t, "the read is for", "no read", "head moved")
        self.refused_read(t)                                                    # the old head's read is not taken again either

    # (d)
    def test_d_read_changes(self):
        t = XT(4)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-1", "points": ["AP1"]})
        self.outside(t, "CHANGES", "changes")
        t = ready()                                                             # CHANGES after an APPROVE on the same head
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2", "points": ["AP1"]})
        self.outside(t, "CHANGES", "changes")

    # (e) live door
    def test_e_read_by_the_author_the_builder_or_a_fixer_live(self):
        for who in ("pm-1", "fde-9", "fixer-1"):                              # author_actor of CREATED, builder of BUILDER_ASSIGNED, fixed_by of a push
            with self.subTest(who=who):
                t = XT(4)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 100, "fixed_by": "fixer-1"})
                self.refused_read(t, dict(READ, actor=who))
                self.outside(t, "no read")

    # (e) an old log that holds such a read (written raw, as an older door took it), folded
    def test_e_read_by_the_author_the_builder_or_a_fixer_in_an_old_log_fold(self):
        for who in ("pm-1", "fde-9", "fixer-1"):
            with self.subTest(who=who):
                t = XT(4)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 100, "fixed_by": "fixer-1"})
                con = db.migrate(db.connect())
                for n, (by, ev, ts) in enumerate(t.log):
                    assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
                r = con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
                con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                            ("T", json.dumps(dict(READ, actor=who)), "FDE", "old-0", r["ts"] + 60, r["rulesets"], r["to_state"], r["to_state"]))
                _, again = ledger.rebuild(con, XE)
                (row,) = again
                s = view(json.loads(row["snapshot"]))
                got = (s["stage"], s["blocked_by"], frozen_at(s))
                self.assertLess(s["stage"], 5, f"an old log's own read folds into stage 5: {got}")

    # (f)
    def test_f_tests_passed_red(self):
        t = ready()
        t.do("CI", {"kind": "CHECK_RED", "name": TESTS, "head": H1})
        self.outside(t, TESTS)
        t = at_pr_without_scan()                                                # red before the read: the read is not taken
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1, OTHERS)
        t.do("CI", {"kind": "CHECK_RED", "name": TESTS, "head": H1})
        self.refused_read(t)
        self.outside(t, TESTS)

    # (g)
    def test_g_tests_passed_skipped(self):
        t = ready()
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": TESTS, "head": H1})
        self.outside(t, TESTS)
        t = at_pr_without_scan()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1, OTHERS)
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": TESTS, "head": H1})
        self.refused_read(t)
        self.outside(t, TESTS)

    # (h)
    def test_h_tests_passed_missing(self):
        t = at_pr_without_scan()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1, OTHERS)
        self.refused_read(t)
        self.outside(t, TESTS)

    # (h) on a new head after stage 5: every other check green on it, Tests passed not yet
    def test_h_tests_passed_missing_on_a_new_head(self):
        t = ready()
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 100})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, OTHERS)
        self.refused_read(t, dict(READ, head=H2, actor="reader-2"))
        self.outside(t, TESTS)

    # (i)
    def test_i_lint_not_approved_for_the_body(self):
        t = ready()
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        self.outside(t, "REVIEW APPROVE", "stamp", "Ready check")

    # (j)
    def test_j_builder_not_approved(self):
        t = ready()
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        self.outside(t, "builder")

    # (k)
    def test_k_ci_scan_not_approved_for_that_head(self):
        t = at_pr_without_scan()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})                      # a scan of another head
        t.green(H1)
        self.refused_read(t)
        self.outside(t, "ci_scan", "scan")

    # (l)
    def test_l_pt_map_ci_not_approved_for_that_head(self):
        t = ready()
        t.do("CI", {"kind": "CHECK_RED", "name": "bifrost-point-map", "head": H1})
        self.outside(t, "bifrost-point-map")
        t = at_pr_without_scan()                                                # one required check other than Tests passed missing: the read is not taken
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1, [n for n in REQ if n != "nocards"])
        self.refused_read(t)
        self.outside(t, "nocards")

    # (m)
    def test_m_a_fold_gives_the_same_stage(self):
        cases = {"a": ready}

        def c():
            t = ready(); t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 100}); t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2}); t.green(H2); return t

        def f():
            t = ready(); t.do("CI", {"kind": "CHECK_RED", "name": TESTS, "head": H1}); return t

        def g():
            t = ready(); t.do("CI", {"kind": "CHECK_SKIPPED", "name": TESTS, "head": H1}); return t

        def i():
            t = ready(); t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"}); return t

        def j():
            t = ready(); t.do("Head", {"kind": "BUILDER_RELEASED"}); return t

        def l():
            t = ready(); t.do("CI", {"kind": "CHECK_RED", "name": "bifrost-point-map", "head": H1}); return t

        cases.update(c=c, f=f, g=g, i=i, j=j, l=l)
        for k, make in cases.items():
            with self.subTest(case=k):
                t = make()
                s = folded(t)
                self.assertEqual((s["stage"], s["blocked_by"]), (t.stage, t.s["blocked_by"]))


if __name__ == "__main__":
    unittest.main()
