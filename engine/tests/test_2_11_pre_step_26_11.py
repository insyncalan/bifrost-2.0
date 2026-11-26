"""Box 2.11, mutation sweep o-2-11-mut at ce7c6a2 (Hawkeye, 26-11). Kills mutant M20: the follow-up check moved after the machine
(ledger.submit calls _follow_up_p0 on the row the machine made, not on the row before MERGED). Every test of test_2_11_labels_26_11,
test_lang_2_11_p0_1of1_26_11b and Lang's test_lang_2_11_p0_26_11e passes with that mutant, since in all of them the machine takes the MERGED.
The place is ruled: Jarvis 26-11 08:38 (WO-M22793) "check at the ledger.py:229-230 MERGED pre-step"; ledger.py _follow_up_p0 docstring
"checked here, before MERGED". So a MERGED that the machine would refuse too (a head that is not the PR head) is refused with the 2.11 words:
the pre-step comes first. (The 2.12 title check is the other way round on purpose, ledger.py:253 "after the machine, so its own words come first".)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_2_11_labels_26_11 import HEAD, Part  # noqa: E402
from xhelpers import H2  # noqa: E402

MACHINE = "merge of bbbbbbbb but the PR head is aaaaaaaa (merge with the exact head)"     # the machine's words for a merge of H2 while the PR head is H1


class PreStep(unittest.TestCase):
    def test_control_the_machine_refuses_a_merge_of_another_head(self):
        p = Part().follow()
        self.assertEqual(p.merge(H2), MACHINE)
        self.assertEqual((p.row()["stage"], p.merged()), (5, []))

    def test_the_follow_up_check_comes_before_the_machine(self):
        for name, p, rule in (
            ("no P0 label", Part().follow([]), "a 'Part of' merge needs its follow-up labelled priority:p0; its labels are []"),
            ("past stage 0", Part().follow(stage=1), "a 'Part of' merge needs its follow-up at stage 0; row T-next is at stage 1"),
            ("release 1.4", Part().follow(release="1.4"), "a 'Part of' merge needs its follow-up in release 1.3; row T-next has release 1.4"),
            ("1 of 1, no P0 label", Part(y=1).follow([]), "a 'Part of' merge needs its follow-up labelled priority:p0; its labels are []"),
        ):
            with self.subTest(name):
                self.assertEqual(p.merge(H2), HEAD + rule)
                self.assertEqual((p.row()["stage"], p.merged()), (5, []))
                self.assertEqual(p.rejected(), [HEAD + rule])


if __name__ == "__main__":
    unittest.main()
