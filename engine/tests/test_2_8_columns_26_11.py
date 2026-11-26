"""Box 2.8 (DONE, 6 Merged to 7 Released), 26-11, Hawkeye helper o-2-8: the per-point columns of the tickets row (merged_in_pr, acceptance_verified_sha)
follow what is already ruled; nothing here asserts the open per-point questions (ruling 3 N17/9.2: a DONE_CHECK naming fewer points is still accepted;
which point is in which part's PR is not recorded anywhere).
Ruled sources: DONE.json voided_by PR_REVERTED to_stage 4; BODY_EDITED and SCOPE_CHANGE to_stage 'stays' (2.10, Jarvis 26-11 08:38: the done-check evidence
is cleared, the merge is a fact); 2.8 door rule (Wanda 26-11 07:37): a live DONE_CHECK carries acceptance_verified_sha; PARTIAL_ROW_RAISED (DONE.json entry_refusals)."""
import json
import unittest

from tests.xhelpers import XT, H1, POINTS
from bifrost.ledger import row_for

SHA, SHA2 = "m" * 40, "z" * 40


def done(head=H1, sha=SHA):
    return {"kind": "DONE_CHECK", "head8": head[:8], "acceptance_verified_sha": sha}


def cols(t):
    r = row_for("9", t._st)
    return json.loads(r["merged_in_pr"]), json.loads(r["acceptance_verified_sha"])


class Columns28(unittest.TestCase):
    def test_k1_before_the_done_check_no_point_is_verified(self):
        t = XT(7)
        self.assertEqual(t.stage, 6)
        self.assertEqual(cols(t), ({p: "2100" for p in POINTS}, {}))

    def test_k2_a_body_edit_clears_the_verified_column_the_merge_stays(self):
        t = XT(7)
        t.do("Product Manager", done())
        self.assertEqual(cols(t)[1], {p: SHA for p in POINTS})
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        self.assertEqual(cols(t), ({p: "2100" for p in POINTS}, {}))
        self.assertEqual(t.stage, 6)
        t.do("Product Manager", done(sha=SHA2))          # the new done-check (APPROVE-DONECHECK) fills it again, with its own sha
        self.assertEqual(cols(t), ({p: "2100" for p in POINTS}, {p: SHA2 for p in POINTS}))

    def test_k3_a_scope_change_clears_the_verified_column(self):
        t = XT(8)
        self.assertEqual(cols(t)[1], {p: SHA for p in POINTS})
        self.assertIsNone(t.refused("Head", {"kind": "SCOPE_CHANGE", "hash": "v3", "points": ["AP1", "AP2", "AP3"]}))
        self.assertEqual(cols(t)[1], {})
        self.assertEqual(t.stage, 7)

    def test_k4_a_revert_empties_both_columns(self):
        t = XT(7)
        t.do("Product Manager", done())
        t.do("Head", {"kind": "PR_REVERTED", "pr": 2100})
        self.assertEqual(t.stage, 4)
        self.assertEqual(cols(t), ({}, {}))
        self.assertIsNotNone(t.refused("Product Manager", done()))

    def test_k5_a_partial_row_gets_no_verified_point(self):
        p = XT(7, parts=(1, 2))
        self.assertEqual(p.stage, 5)
        self.assertIn("PARTIAL_ROW_RAISED", p.refused("Product Manager", done()))
        self.assertEqual(cols(p)[1], {})
        self.assertIsNone(p.s["done"])

    def test_k6_a_refused_done_check_leaves_the_columns(self):
        t = XT(7)
        was = cols(t)
        for by, ev in (("Head", done()), ("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8]}),
                       ("Product Manager", done(sha="  ")), ("Product Manager", done(head="b" * 40))):
            self.assertIsNotNone(t.refused(by, ev), (by, ev))
            self.assertEqual(cols(t), was, (by, ev))


if __name__ == "__main__":
    unittest.main()
