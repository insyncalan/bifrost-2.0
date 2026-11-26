"""26-11, Lang's read of F1 (r4-rep), point 7 (S5, S5b, S5c): the behaviour s71's N8 rework changes, pinned. The row of Lang's test (L(7), part 1 merged by PR 2100, the parts named 1 of 2, PR 2300 opened and closed unmerged),
then the parts named again with no PR open, then the count changed (by a PARTS_SET with another y, or by the event PART_COUNT_CHANGED, or by both), then a new PR: the merge of it goes through, live and rebuilt.
On master 70b1b0f (= d3b871e's code) it is refused, "part count changed: titles and row disagree" (core.mjs voids at every PARTS_SET with another y and at every event).
The ruling it rests on: N8 (the Head 25-11 13:48, M21119; CHECKLIST.md:781 of 70b1b0f) on 07:24's letter (M20061, M20062: "PARTS_SET is demanded again only when a PR was open or a part merged", lang-open-rulings-25-11.md:87):
nothing came since the last naming, so the changed count asks for no second naming. Recorded there as PROVISIONAL, to ALAN; the break note of 25-11 22:34 (item 6) says "PROV lifted on N4 N8 ... (M21173): words to renew" (M21173 itself not seen). [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 5: 'N8: yes, no second naming when no PR was open and nothing merged since.' (alan-answers-14-31-25-11.md:6 (Alan approved 'exactly these 7')); Lang stale-labels-6a3ee89]
S5c (the event and no PARTS_SET after it), moved 26-11 by Q2 = B (Wanda, Bifrost design owner, 04:51, WO-M22271): INV:96 holds (the Head 25-11 06:25, M19899, FINAL; CHECKLIST.md:387): after the event
PART_COUNT_CHANGED the merge is refused, "merge refused: part count changed: titles and row disagree", until a PARTS_SET names the parts again (core.mjs PART_COUNT_CHANGED voids again at every event, as master).
Before (s71-land, never committed) S5c asserted the merge went through: test_s5c_named_again_then_the_event_only, now test_s5c_the_event_only_holds_the_merge_until_parts_set."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from test_f1_lang_26_11 import N, OPEN, PCC, PRE, SAYS, UP  # noqa: E402
from xhelpers import H2  # noqa: E402

DISAGREE = "part count changed: titles and row disagree"      # core.mjs:148, MERGED refuses with it (core.mjs MERGED: `merge refused: ${DISAGREE}`)


class N8Merges(unittest.TestCase):
    def merges(self, steps, stage, merged):
        t = L(7)
        for by, ev in (*PRE, *steps, OPEN(2500, H2), *UP(H2)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertNotIn(SAYS, t.s["blocked_by"] or "")
        self.assertIsNone(t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}))
        self.assertEqual(t.s["stage"], stage)
        self.assertEqual([str(p["pr"]) for p in t.s["parts"]["merged"]], merged)
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["stage"], stage)

    def test_s5_named_again_then_another_count(self):
        self.merges((N(1, 2), N(1, 3)), 5, ["2100", "2500"])

    def test_s5b_named_again_the_event_then_another_count(self):
        self.merges((N(1, 2), PCC, N(1, 3)), 5, ["2100", "2500"])



class Inv96(unittest.TestCase):
    def test_s5c_the_event_only_holds_the_merge_until_parts_set(self):
        t = L(7)
        for by, ev in (*PRE, N(1, 2), PCC, OPEN(2500, H2), *UP(H2)):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertEqual(t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}), f"merge refused: {DISAGREE}")
        self.assertEqual(t.s["stage"], 5)
        self.assertTrue(t.rebuilt_equal())
        self.assertIsNone(t.do(*N(1, 2)[:1], dict(N(1, 2)[1])))
        self.assertIsNone(t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}))
        self.assertEqual(t.s["stage"], 6)
        self.assertEqual([str(p["pr"]) for p in t.s["parts"]["merged"]], ["2100", "2500"])
        self.assertTrue(t.rebuilt_equal())
        self.assertEqual(t.s["stage"], 6)


if __name__ == "__main__":
    unittest.main()
