"""25-11 06:41, the upgrade test (files written by the real code of 983e54a to 7a83c55): an imported row stored at 6 'done-check withdrawn' holds no fact of it, and the first event after the upgrade, the sweep's own too, released and shipped it.
The withdrawal it shows stands (M19826, PROV: it ends only by a NEW tag and its check). READING, the safe side: such a row does not say which tag it was withdrawn at, so the tag it holds is not the new one, also when it was checked again. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R7: 'keep' (its question: 'a withdrawal ends only by a new exact tag CI observed AND its check (PROV...)') (lang-alan-questions-25-11-v2.md:11, :30); Lang stale-labels-6a3ee89]"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, scheduler  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, XE  # noqa: E402

T = 1_700_000_000


ROWS = [(v, f, c) for v in (True, None) for f in (True, False) for c in (True, False)]


class Withdrawn(unittest.TestCase):


    def test_a_native_row_is_as_before(self):
        from xhelpers import XT
        t = XT(8)
        t.do("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})
        self.assertEqual((t.stage, t.s.get("done_withdrawn")), (6, None))
        t.do("CI", {"kind": "HEADER_EDITED"})
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.stage, t.s.get("done_withdrawn")), (7, None))


if __name__ == "__main__":
    unittest.main()
