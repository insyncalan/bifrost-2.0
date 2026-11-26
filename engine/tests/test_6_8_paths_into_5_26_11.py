"""Box 6.8 (Phase 6; Wanda 26-11 11:58 ruling, the Human 11:48 "we should not move tickets into Merge ready unless they are compliant"), the second file beside
test_6_8_ready_to_merge_26_11.py: (1) the hold of a new head after stage 5 names each missing piece (the probe's RED h2); (2) every path by which a row can show stage 5 is held
when the row is not compliant (the derivation, the fold, the import, the CLI correct, a pin, a hold, a loop resolved by the Head, a part of a PARTIAL row); (3) Q1: the read a pure
merge of main carries stays as built and is marked PROVISIONAL (A1) at its code line. Scratch state only (in-memory sqlite for the fold).
Sites of stage 5 in core.mjs on ce7c6a2: deriveChain :119-121 (the only computation of 5 for an open PR), :90 with MIGRATED :1187 (an import), afterMerge :137-138 (a merged PARTIAL row), derive :225 (PARTIAL)."""
import json
import random
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger  # noqa: E402
from bifrost.common import frozen_at  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

CORE = Path(__file__).resolve().parent.parent / "xstate" / "core.mjs"
HOLD = "scan and checks missing on the new head"
TESTS = "Tests passed"
OTHERS = [n for n in REQ if n != TESTS]
READ2 = {"kind": "READ_APPROVE", "head": H2, "actor": "reader-2", "points": list(POINTS)}


def at5_then_push(step=6, **kw):
    t = XT(step)
    t.do("CI", dict({"kind": "NEW_COMMIT", "head": H2, "size": 100}, **kw))
    return t


def fold(t):
    """The log of `t` through the Ledger's door, then ledger.rebuild (fold=True): the row after the rebuild, and where it froze (None: it did not)."""
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", (n, ev, r)
    _, again = ledger.rebuild(con, XE)
    (row,) = again
    s = view(json.loads(row["snapshot"]))
    return s, frozen_at(s)


def compliant(s):
    """-> None when a row at 5 is compliant on the exact head of its open PR (6.8), else what is not. A merged or PARTIAL or imported row is not asked here."""
    pr = s["pr"]
    if s["stage"] != 5 or not pr or pr["state"] != "open" or s.get("legacy") or (s.get("parts") and s["parts"]["merged"]):
        return None
    head, r, c, scan, lint, b = pr["head"], s["read"], s["checks"].get(TESTS), s["ci_scan"], s["lint"], s["builder"]
    if not r or r["verdict"] != "APPROVE" or r["head8"] != head[:8]:
        return f"no READ APPROVE on {head[:8]}: {r}"
    if r["actor"] in {s["author_actor"], b and b["actor"], *s["fixers"], *(pr.get("builders") or [])}:
        return f"the read is by the author, a builder or a fixer: {r['actor']}"
    if not c or c["head"] != head or c["result"] != "green":
        return f"Tests passed not green on {head[:8]}: {c}"
    if not scan or scan["head"] != head:
        return f"ci_scan not on {head[:8]}: {scan}"
    if any(not (s["checks"].get(n) and s["checks"][n]["head"] == head and s["checks"][n]["result"] == "green") for n in REQ):
        return f"a required check not green on {head[:8]}: {s['checks']}"
    if not lint or lint["hash"] != s["body_hash"] or lint["ready_hash"] != s["body_hash"] or not b or b["points_hash"] != s["body_hash"]:
        return "gate 0 or 1 not approved for the body"
    return None


class NewHeadHoldNamesEachMissingPiece(unittest.TestCase):
    """The probe's RED h2 (p-6-8/RESULT.md finding 1): core.mjs:101 returned the fixed words for every hold."""

    def test_h2_tests_passed_missing_on_the_new_head_is_named(self):
        t = at5_then_push()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, OTHERS)
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, f"{HOLD}: {TESTS}"))
        why = t.refused("FDE", dict(READ2))
        self.assertEqual(why, f"a read needs the scan and the checks first: {HOLD}: {TESTS}")
        t.green(H2, [TESTS])
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))
        t.do("FDE", dict(READ2))
        self.assertEqual(t.stage, 5)

    def test_each_missing_piece_is_named_in_order(self):
        for scan in (False, True):
            for k in range(len(REQ) + 1):
                given = REQ[:k]
                with self.subTest(scan=scan, given=given):
                    t = at5_then_push()
                    if scan:
                        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
                    t.green(H2, given) if given else None
                    missing = ([] if scan else ["ci_scan"]) + REQ[k:]
                    if missing:
                        self.assertEqual((t.stage, t.s["blocked_by"]), (4, f"{HOLD}: {', '.join(missing)}"))
                    else:
                        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))

    def test_a_check_of_the_old_head_does_not_take_a_name_away(self):
        t = at5_then_push()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, OTHERS)
        t.do("CI", {"kind": "CHECK_GREEN", "name": TESTS, "head": H1})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, f"{HOLD}: {TESTS}"))

    def test_from_4_without_a_void_line_too(self):
        """XT(5) is at 5 with Scan missing: no clean merge state; and a row at 4 with a read held (R5a)."""
        t = at5_then_push(step=5)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, f"{HOLD}: {', '.join(REQ)}"))

    def test_the_void_line_keeps_the_fixed_words(self):
        t = at5_then_push()
        self.assertEqual((t.s["last_void"]["event"], t.s["last_void"]["blocked_by"]), ("NEW_COMMIT", HOLD))
        self.assertEqual(t.s["new_head_at_5"], H2)

    def test_the_fold_gives_the_same_words(self):
        for given in ([], OTHERS, REQ):
            with self.subTest(given=given):
                t = at5_then_push()
                t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
                t.green(H2, given) if given else None
                s, frozen = fold(t)
                self.assertIsNone(frozen)
                self.assertEqual((s["stage"], s["blocked_by"]), (t.stage, t.s["blocked_by"]))

    def test_a_pure_merge_during_the_hold_keeps_naming(self):
        t = at5_then_push()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, OTHERS)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, f"{HOLD}: {TESTS}"))


class OtherPathsIntoFive(unittest.TestCase):
    def test_import_old_stage_5_or_6_without_a_green_read_is_4_and_with_one_cannot_merge(self):
        for old in (5, 6):
            for green, want in ((None, 4), (False, 4), (True, 5)):
                with self.subTest(old=old, green=green):
                    t = XT.__new__(XT)
                    t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
                    t.do("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None})
                    leg = {"stage": old, "src": "x", **({} if green is None else {"read_green_head": green})}
                    t.do("Head", {"kind": "MIGRATED", "row": "R1", "legacy": leg, "source": "s"})
                    self.assertEqual(t.stage, want)
                    self.assertIn("no gate evidence yet", t.s["blocked_by"])          # never (5, None): the import is a fact, not proof
                    self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))

    def test_cli_correct_cannot_type_5(self):
        t = XT(4)
        with self.assertRaises(cli.Refused) as e:
            cli.plan("correct", "T", ["correct", "T", "5"], {"reason": "r", "by": "w", "pin": True, "expires": "1900000000"}, t.s)
        self.assertIn("stage 5 cannot be typed in", str(e.exception))
        self.assertEqual(t.stage, 4)

    def test_a_pin_keeps_the_derived_stage(self):
        t = XT(4)
        t.do("Head", {"kind": "PIN", "reason": "r", "by": "w", "expires": t.ts + 9999})
        self.assertEqual((t.stage, t.s["pinned"]["stage"]), (4, 4))
        t.do("CI", {"kind": "CHECK_RED", "name": TESTS, "head": H1})
        self.assertLess(t.stage, 4)

    def test_a_resume_after_a_hold_does_not_lift_a_non_compliant_row_to_5(self):
        t = XT(4)
        t.do("Head", {"kind": "HOLD", "reason": "x"})
        t.do("CI", {"kind": "CHECK_RED", "name": TESTS, "head": H1})
        t.do("Head", {"kind": "RESUME", "reason": "y"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (3, "required check red: Tests passed"))
        self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}))

    def test_a_loop_resolved_by_the_head_after_the_second_return_does_not_lift_to_5(self):
        t = at5_then_push()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        t.do("FDE", dict(READ2))
        self.assertEqual(t.stage, 5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 100})                  # the second return
        esc = t.s["flags"].get("escalated")
        self.assertTrue(esc, t.s["flags"])
        t.do(esc["role"], {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "seen"})
        self.assertLess(t.stage, 5)
        self.assertEqual(t.s["blocked_by"], f"{HOLD}: ci_scan, {', '.join(REQ)}")

    def test_a_read_raw_in_an_old_log_before_tests_passed_does_not_fold_to_5(self):
        """Q2 / R2 as built: the fold does not let a read in that the live door refused; the row stops (frozen) or stays below 5."""
        t = XT(3)
        t.green(H1, OTHERS)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        r = con.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        con.execute("INSERT INTO events (ticket,event,signed_by,order_ref,ts,rulesets,from_state,to_state) VALUES (?,?,?,?,?,?,?,?)",
                    ("T", json.dumps({"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}), "FDE", "old-0", r["ts"] + 60, r["rulesets"], r["to_state"], r["to_state"]))
        _, again = ledger.rebuild(con, XE)
        (row,) = again
        s = view(json.loads(row["snapshot"]))
        self.assertLess(s["stage"], 5, (s["stage"], s["blocked_by"]))

    def test_partial_row_shows_5_but_its_open_part_cannot_merge_until_compliant(self):
        """derive :225 (ce7c6a2) shows 5 (PARTIAL) for a row with a merged part whatever its open part has: QUESTION FOR THE HEAD in RESULT.md. Here: the open part is held."""
        t = XT().reach(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
        self.assertEqual(t.stage, 5)
        self.assertIn("the open part is at stage 2", t.s["blocked_by"])
        self.assertIn("merge needs", t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}))


class CarriedReadIsProvisional(unittest.TestCase):
    def test_q1_a_pure_merge_of_main_carries_the_read_as_built(self):
        for f in ("pure_merge_of_main", "identical_patch"):
            with self.subTest(f=f):
                t = XT(6)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, f: True})
                self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))
                self.assertEqual((t.s["read"]["head8"], t.s["read"]["carried_from"]), (H2[:8], H1[:8]))

    def test_the_carry_line_is_marked_provisional_a1(self):
        lines = CORE.read_text().splitlines()
        (i,) = [n for n, x in enumerate(lines) if "s.read = { ...s.read, head8: cut(e.head, 8), carried_from: old8 }" in x]
        above = "\n".join(lines[max(0, i - 3):i + 1])
        self.assertRegex(above, r"A1 PROVISIONAL")
        self.assertRegex(above, r"6\.8 Q1")


class NoPathReachesFiveNonCompliant(unittest.TestCase):
    """A seeded walk over the events that move a row near 5: after every accepted event a row at 5 with an open PR is compliant on its exact head (or carries a read,
    A1 PROVISIONAL); at the end of each walk the fold gives the same row."""
    HEADS = [c * 40 for c in "abcdef0123456789"]

    def events(self, t, rnd):
        pr = t.s["pr"]
        head = pr["head"] if pr and pr["state"] == "open" else H1
        old = rnd.choice([H1, head])
        new = self.HEADS[(self.HEADS.index(head) + 1) % len(self.HEADS)] if head in self.HEADS else H2
        who = rnd.choice(["reader-1", "reader-2", "pm-1", "fde-9", "fixer-1"])
        return rnd.choice([
            ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": who, "points": list(POINTS)}),
            ("FDE", {"kind": "READ_APPROVE", "head": old, "actor": who, "points": list(POINTS)}),
            ("FDE", {"kind": "READ_CHANGES", "head": head, "actor": who, "points": ["AP1"]}),
            ("CI", {"kind": "CHECK_GREEN", "name": rnd.choice(REQ + ["Scan"]), "head": rnd.choice([head, old])}),
            ("CI", {"kind": "CHECK_GREEN", "name": TESTS, "head": head}),
            ("CI", {"kind": rnd.choice(["CHECK_RED", "CHECK_SKIPPED"]), "name": rnd.choice(REQ), "head": rnd.choice([head, old])}),
            ("CI", {"kind": "CI_SCAN_GREEN", "head": rnd.choice([head, old])}),
            ("CI", {"kind": "NEW_COMMIT", "head": new, "size": 100, **rnd.choice([{}, {"pure_merge_of_main": True}, {"fixed_by": "fixer-1"}])}),
            ("CI", {"kind": "MERGE_STATE", "state": rnd.choice(["clean", "dirty"])}),
            ("FDE", {"kind": "BODY_EDITED", "hash": f"v{rnd.randint(2, 9)}"}),
            ("Head", {"kind": "BUILDER_RELEASED"}),
            ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}),
        ])

    def test_walk(self):
        rnd = random.Random(68)
        for walk in range(25):
            t = XT(rnd.choice([3, 4, 5, 6]))
            for step in range(14):
                by, ev = self.events(t, rnd)
                t.refused(by, ev)
                why = compliant(t.s)
                if why and t.s["read"] and t.s["read"].get("carried_from"):
                    why = None                                                       # A1 PROVISIONAL: a carried read is kept as built (6.8 Q1)
                self.assertIsNone(why, f"walk {walk} step {step} {ev}: at 5 and {why}")
            s, frozen = fold(t)
            self.assertIsNone(frozen, f"walk {walk}")
            self.assertEqual((s["stage"], s["blocked_by"]), (t.stage, t.s["blocked_by"]), f"walk {walk}")


if __name__ == "__main__":
    unittest.main()
