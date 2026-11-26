"""PLAN 2.11 (cb-2-11 v2, 26-11, candidate for Hawkeye): a follow_up_id with no letter or digit in it is no id, as "" and null
are already: the SAYS rule of needWords (core.mjs:45-46), not String.trim(). So " ", "\t", NBSP, ideographic space, BOM,
line separator, zero-width, Hangul filler, "-", "#", NUL are refused with the same words; an id with a letter or a digit is still taken;
a 1-of-1 row needs none; an old log folds as it was accepted. One fresh ticket per case."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import XE, XT  # noqa: E402

NEEDS = "a partial ticket needs a follow-up ticket id"

# trim() removes these too
BLANK = ("", " ", "\t", " \n ", "\xa0", "\ufeff", "\u3000", "\u2028")
# trim() keeps these; SAYS refuses them (Hawkeye's read cb-2-11, finding 1)
NO_LETTER_NO_DIGIT = ("\u200b", "\u200b\u200b", "\ufeff\u200b", "\u3164", "-", "#", "\x00", " - ")


def parts(fid, x=1, y=2):
    return {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": fid}


class BlankFollowUp(unittest.TestCase):
    def test_blank_ids_are_refused_like_a_missing_one(self):
        for fid in BLANK:
            with self.subTest(fid=fid):
                t = XT(stage=2)
                self.assertEqual(t.refused("Head", parts(fid)), NEEDS)
                self.assertIsNone(t.s.get("parts"))

    def test_an_id_with_no_letter_or_digit_is_refused(self):
        for fid in NO_LETTER_NO_DIGIT:
            with self.subTest(fid=fid):
                t = XT(stage=2)
                self.assertEqual(t.refused("Head", parts(fid)), NEEDS)
                self.assertIsNone(t.s.get("parts"))

    def test_an_id_with_a_letter_or_digit_is_taken_as_given(self):
        for fid in ("F-1", "#7", "\u200bT", "\x00F", "\u0424-1", "\u0667", 7):      # \u0424 a Cyrillic letter, \u0667 an Arabic-Indic digit: any letter or digit, not only ASCII
            with self.subTest(fid=fid):
                t = XT(stage=2)
                self.assertIsNone(t.refused("Head", parts(fid)))
                self.assertEqual(t.s["parts"]["follow_up_id"], fid)

    @unittest.skip("Head/ALAN: not ruled whether an id with spaces around it (' F-1 ') is stored as given or trimmed (Hawkeye's read cb-2-11, finding 2); behaviour left as is: stored as given")
    def test_an_id_with_spaces_around_it_is_stored_as_given(self):
        t = XT(stage=2)
        self.assertIsNone(t.refused("Head", parts(" F-1 ")))
        self.assertEqual(t.s["parts"]["follow_up_id"], " F-1 ")

    def test_one_of_one_needs_no_follow_up(self):
        for fid in (" ", "\u200b", "-"):
            with self.subTest(fid=fid):
                self.assertIsNone(XT(stage=2).refused("Head", parts(fid, 1, 1)))

    def test_such_an_id_in_an_old_log_folds(self):
        for fid in (" ", "\u200b", "\u3164", "-", "#", "\x00"):
            with self.subTest(fid=fid):
                t = XT(stage=2)
                st = XE.decide(t._st, "Head", parts(fid), t.ts + 60, fold=True)
                self.assertEqual(st["context"]["parts"]["follow_up_id"], fid)


if __name__ == "__main__":
    unittest.main()
