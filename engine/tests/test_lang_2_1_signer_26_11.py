"""Lang 26-11, head 14777f2, plan box 2.1 (docs/bifrost-2.0-build-plan-24-11.md:63): "LINT (0 to 1): hash of the hashed body sections;
REVIEW APPROVE stamp `v<hash>`; Ready check by the Product Manager; BODY_EDITED voids and returns the ticket to stage 0."

Survivor P2d (Lang-tick-2.1-6a3ee89-26-11.md P2 row; Lang-tick-skeptic3-6a3ee89-26-11.md:34): the word between "REVIEW APPROVE" and
v<hash> made optional in bifrost/lint.py:27 STAMP_RE (`\\s+\\S+\\s+v` -> `\\s+(?:\\S+\\s+)?v`, and the 2.1 read's form `\\s+\\S*\\s*v`).
No test in the suite feeds `REVIEW APPROVE v<hash>` with no word in between; the head reads it as no stamp (NONE).

QUESTION FOR THE HEAD (class NoWordBetween): the box text writes the stamp as `REVIEW APPROVE stamp v<hash>` and names no word between.
The word comes from elsewhere: docs/bifrost-invalidation-rule-example-23-11.md:33 and docs/bifrost-ledger-rewrite-plan-23-11.md:115 write
`REVIEW APPROVE <row> v<hash>` / `<ticket>` (a row, not a signer); build/tests/test_lint_2_1.py:39 and :98 write a name and say "the old
lint regex needs 'REVIEW APPROVE <word> v<6 to 40 hex>'" (parity with the old lint, not a box word). Who signs is checked separately in
evaluate_gate through `signers` (lint.py:274-290), not from the stamp text. Ruling 2 (CHECKLIST.md:237, PROVISIONAL) is about an edit at
stage 6 or 7 and does not touch the stamp form; no ruling on the stamp's middle word was found. These tests pin the head's behaviour
(no word -> not a stamp); if the Head rules that `REVIEW APPROVE v<hash>` is a stamp, drop that class.

Class StampAsTheBoxStatesIt pins only what the box text says (a REVIEW APPROVE stamp carrying v<current hash> lets LINT pass with the
Product Manager's Ready check; an edit voids it). It is green on the head and on both mutants (control).

Run from build/: python3 -m unittest tests.test_lang_2_1_signer_26_11 (BIFROST_BUILD overrides; default is the folder above tests/).
Reads no shared engine; never calls XE.close()."""
import os
import sys
import unittest
from pathlib import Path

BUILD = Path(os.environ.get("BIFROST_BUILD") or Path(__file__).resolve().parent.parent).resolve()
if str(BUILD) not in sys.path:
    sys.path.insert(0, str(BUILD))
from bifrost import lint  # noqa: E402

BODY = """**Header: row 9, written 26-11**

## Numbered points
AP1 | the box is 40 px wide | 40 | all | all | spec

## Words
Box: the square around the label.

## Definition of done
AP2 | the page loads | yes | all | all | spec

## Scope
in: the box
"""
H = lint.points_hash(BODY)            # 'v' + 8 hex
SIGNERS = [{"role": "FDE", "name": "Bob"}, {"role": "Product Manager", "name": "Pam"}]


class StampAsTheBoxStatesIt(unittest.TestCase):
    """Control, box words only. GREEN on 14777f2 and with P2d."""

    def test_stamp_with_the_current_hash_passes_with_the_ready_check(self):
        g = lint.evaluate_gate(BODY, ["REVIEW APPROVE Bob " + H], SIGNERS, author="Alice")
        self.assertEqual((g["ok"], g["status"]["status"], g["status"]["approval_hash"]), (True, "CURRENT", H))

    def test_an_edit_voids_the_stamp(self):
        new = BODY.replace("| 40 |", "| 41 |")
        g = lint.evaluate_gate(new, ["REVIEW APPROVE Bob " + H], SIGNERS, author="Alice")
        self.assertFalse(g["ok"])
        self.assertEqual(g["status"]["status"], "STALE")
        self.assertEqual([(v["event"], v["to_stage"]) for v in g["voided"]], [("BODY_EDITED", 0)])


class NoWordBetween(unittest.TestCase):
    """QUESTION FOR THE HEAD (see module docstring): `REVIEW APPROVE v<hash>` with no word between is not a stamp on 14777f2.
    GREEN on 14777f2; RED with P2d (either form)."""

    def test_parse_finds_no_stamp(self):
        self.assertEqual(lint.parse_stamps("", ["REVIEW APPROVE " + H]), [])
        self.assertEqual(lint.parse_stamps(BODY + "\nREVIEW APPROVE " + H + "\n", []), [])

    def test_status_is_none(self):
        s = lint.stamp_status(BODY, ["REVIEW APPROVE " + H])
        self.assertEqual((s["status"], s["approval_hash"]), ("NONE", ""))

    def test_it_does_not_replace_an_earlier_stale_stamp(self):
        # last stamp counts (lint.py:212); a no-word line after a stale named stamp leaves the status STALE
        new = BODY.replace("| 40 |", "| 41 |")
        s = lint.stamp_status(new, ["REVIEW APPROVE Bob " + H, "REVIEW APPROVE " + lint.points_hash(new)])
        self.assertEqual((s["status"], s["approval_hash"]), ("STALE", H))

    def test_gate_refuses_with_no_stamp(self):
        g = lint.evaluate_gate(BODY, ["REVIEW APPROVE " + H], SIGNERS, author="Alice")
        self.assertFalse(g["ok"])
        self.assertIn("no REVIEW APPROVE stamp (hash now %s)" % H, g["problems"])


if __name__ == "__main__":
    unittest.main()
