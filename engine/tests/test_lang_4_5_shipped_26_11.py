"""26-11, Lang: the one test that plan box 4.5 lacks at 6b2bbf9 (leads/Lang-tick-4.5-6b2bbf9-26-11.md Point 1; skeptic
leads/Lang-tick-skeptic-6b2bbf9-26-11.md 4.5 F1). Engine level (XT); scratch state only.

Box (docs/bifrost-2.0-build-plan-24-11.md:108): "A `closed` state, driven by the observed GitHub close; a mismatch is an alarm."
The kinds the Head may close with, with no release: docs/bifrost-ledger-rewrite-plan-23-11.md:135 "`closed` (closed without a release:
superseded, duplicate, withdrawn ...)". So "shipped" comes ONLY from an observed GitHub close (ISSUE_OBSERVED, CI only), settled by
settleClosed (core.mjs:276-278), which stamps `observed`.

S1: the Head's CLOSE with close_kind "shipped" is refused at the door, at every stage, the state untouched; no other role may sign CLOSE.
    The CLOSE handler (core.mjs:903-906) guards only on CLOSE_KINDS (core.mjs:12). Kills mutant A4 ('shipped' added to CLOSE_KINDS),
    which survived the whole suite at 6b2bbf9 (tick read; skeptic: 53 close-related files, 758 tests OK).
S2: the observed close still lands "shipped" (with `observed` = the look's seen_ts, ref GitHub).
S3: the Head's own kinds (superseded, duplicate, withdrawn) are still accepted and carry no `observed`.
S4: DISPOSED "shipped" (the kept `dispose` command, plan 4.1; core.mjs:24, :1006-1009) records a disposition and does not close the row.
Invariant held by all four: whenever closed.kind is "shipped", closed.observed is a whole second and GitHub was last seen closed.

QUESTION FOR THE HEAD (does not change this test): rewrite plan :132 leaves TO CONFIRM whether Dum-E's close op may close "shipped items
with a stated reason". If it does so on GitHub, the Ledger sees it as an observed close (S2); if the Head wants a typed shipped CLOSE in the
Ledger, the box words (:108) would need a ruling, and S1 would change.
NOT COVERED, PROVISIONAL, ALAN: how a rebuild folds an OLD log that holds a Head CLOSE "shipped" (the replay split, CHECKLIST :286, :370;
M19687, lang-open-rulings :72). This file tests the door only.
Expected on 6b2bbf9: all green (the head already refuses it; only the test was missing). Under A4: S1 red."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, XT  # noqa: E402

HEAD_KINDS = ("superseded", "duplicate", "withdrawn")


def seen(t, state, reason=None):
    t.do("CI", {"kind": "ISSUE_OBSERVED", "state": state, "reason": reason, "seen_ts": t.ts + 60})


def close(kind):
    return {"kind": "CLOSE", "close_kind": kind, "ref": "T9", "reason": "typed by the Head"}


def assert_shipped_is_observed(tc, t):
    c = t.s["closed"]
    if c and c["kind"] == "shipped":
        tc.assertIsInstance(c.get("observed"), int, c)
        tc.assertEqual((t.s["gh"] or {}).get("state"), "closed", c)


class HeadCannotTypeShipped(unittest.TestCase):
    def test_s1_the_heads_close_shipped_is_refused_at_every_stage(self):
        for stage in range(0, 9):                                               # XT step 8 = Released with the tag check passed, nothing owed
            t = XT(stage)
            why = t.refused("Head", close("shipped"))
            self.assertIsNotNone(why, f"step {stage}: the Head typed a shipped close")
            self.assertIn("close kind 'shipped'", why)
            self.assertIsNone(t.s["closed"], f"step {stage}")

    def test_s1_a_delivered_row_with_github_still_open_is_not_shipped_by_the_head(self):
        t = XT(8)
        seen(t, "open")
        self.assertIsNotNone(t.refused("Head", close("shipped")))
        self.assertEqual((t.s["closed"], t.s["gh_alarm"]["text"]), (None, "Released in the Ledger but open on GitHub"))

    def test_s1_after_a_reopen_the_head_cannot_ship_it_again_by_hand(self):
        t = XT(8)
        seen(t, "closed", "completed")
        t.do("Head", {"kind": "REOPEN"})
        self.assertIsNotNone(t.refused("Head", close("shipped")))
        self.assertIsNone(t.s["closed"])

    def test_s1_no_other_role_signs_close_and_no_spelling_slips_through(self):
        t = XT(8)
        for role in ("FDE", "Product Manager", "Human", "CI", "Scheduler", "wanda"):
            self.assertIsNotNone(t.refused(role, close("shipped")), role)
        for kind in ("Shipped", "SHIPPED", " shipped", "shipped ", "released", "completed", "", None):
            self.assertIsNotNone(t.refused("Head", close(kind)), repr(kind))
        self.assertIsNone(t.s["closed"])


class ObservedCloseStillShips(unittest.TestCase):
    def test_s2_the_observed_close_lands_shipped(self):
        t = XT(8)
        seen(t, "closed", "completed")
        c = t.s["closed"]
        self.assertEqual((c["kind"], c["ref"], c["observed"]), ("shipped", "GitHub", t.ts))
        assert_shipped_is_observed(self, t)

    def test_s2_a_close_seen_at_the_merge_ships_once_the_tag_check_passes(self):
        t = XT(7)
        seen(t, "closed", "completed")
        self.assertIsNone(t.s["closed"])
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(t.s["closed"]["kind"], "shipped")
        assert_shipped_is_observed(self, t)


class HeadKindsStillAccepted(unittest.TestCase):
    def test_s3_each_head_kind_closes_with_no_observed_mark(self):
        for stage in (0, 2, 5, 7, 8):
            for kind in HEAD_KINDS:
                t = XT(stage)
                self.assertIsNone(t.refused("Head", close(kind)), (stage, kind))
                c = t.s["closed"]
                self.assertEqual((c["kind"], c["ref"], c["reason"]), (kind, "T9", "typed by the Head"))
                self.assertNotIn("observed", c)

    def test_s3_a_head_close_then_an_observed_close_stays_the_heads_kind(self):
        t = XT(8)
        t.do("Head", {"kind": "CLOSE", "close_kind": "superseded", "ref": "T9", "reason": "r"})
        seen(t, "closed", "completed")
        self.assertEqual(t.s["closed"]["kind"], "superseded")              # settleClosed ships only a row not already closed (core.mjs:278)


class DisposeIsNotAClose(unittest.TestCase):
    def test_s4_disposed_shipped_does_not_close_the_row(self):
        t = XT(2)
        t.do("Head", {"kind": "DISPOSED", "disposition": "shipped", "ref": "T9", "reason": "r"})
        self.assertEqual((t.s["closed"], t.s["disposition"]["kind"]), (None, "shipped"))
        assert_shipped_is_observed(self, t)


if __name__ == "__main__":
    unittest.main()
