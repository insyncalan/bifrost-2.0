"""26-11, Lang: box 2.9 (rulesets/TAG.json), the two text mutants that survived tests.test_rulesets_1_9_2 (21 OK) at 6a3ee89
(leads/Lang-tick-2.9-6a3ee89-26-11.md P3; leads/Lang-tick-skeptic3-6a3ee89-26-11.md:51). Re-placed on 14777f2.

AS BUILT. DECISIONS 59 / A4 is OPEN (ALAN): no ruling text on "report-only for the first two cuts" in docs/rulings-26-11.md; the
only text is a recommendation (docs/bifrost-ruleset-open-questions-24-11.md, Q13). This file pins the WORDS of TAG.json as built on
14777f2, nothing else. It does not say the words are right, and it does not test behaviour: on the code the first TAG_CHECK miss
blocks the label (xstate/core.mjs:976 on 14777f2, :944 on 6a3ee89), which is the opposite of the words at TAG.json:7. If DEC 59 is
ruled, change the strings here to the ruled words; do not keep these strings to fit.

T1: approves (TAG.json:7), exact. Kills mutant M1: "does not yet lower or block" -> "lowers and blocks".
T2: TAG_CHECK_MISS void text (TAG.json:22), exact. Kills mutant M2: "; enforced from the first cut" appended after the phrase.
The existing test (tests/test_rulesets_1_9_2.py:143-145) checks substrings only, so both survived it.

Reads the JSON file only; no engine, no XE.
Run: BIFROST_BUILD=<tree>/build python3 -m unittest -v test_lang_2_9_text_26_11
Expected on 14777f2: 2 tests OK."""
import json
import os
import unittest
from pathlib import Path

BUILD = Path(os.environ.get("BIFROST_BUILD") or Path(__file__).resolve().parent.parent).resolve()   # default: the folder above tests/
TAG = BUILD / "rulesets" / "TAG.json"

# AS BUILT on 14777f2 (DEC 59 OPEN, ALAN): the words, not a ruling
APPROVES_AS_BUILT = (
    "a tag matching the exact release version (rc, beta, alpha never count), the issue closed, and the tag check that each "
    "point's file:line and test are in the tag tree; REPORT-ONLY for the first two cuts: a miss is listed to Jarvis and recorded, "
    "it does not yet lower or block the row"
)
MISS_TEXT_AS_BUILT = "a tag-check miss: the label is not set; patch release or re-label (report-only for the first two cuts)"


def tag():
    return json.loads(TAG.read_text(encoding="utf-8"))


class TagWordsAsBuilt(unittest.TestCase):
    def test_t1_approves_words_as_built(self):
        """AS BUILT (DEC 59 OPEN, ALAN): TAG.json:7 approves, exact."""
        self.assertEqual(tag()["approves"], APPROVES_AS_BUILT)

    def test_t2_tag_check_miss_text_as_built(self):
        """AS BUILT (DEC 59 OPEN, ALAN): TAG.json:22, the TAG_CHECK_MISS void text, exact; one such line."""
        lines = [v for v in tag()["voided_by"] if v["event"] == "TAG_CHECK_MISS"]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["text"], MISS_TEXT_AS_BUILT)


if __name__ == "__main__":
    unittest.main()
