"""25-11 09:17, ruling a (M20417, PROVISIONAL; Alan's lines 22 and 28: a NEW tag was 'not seen on it before'); released by ALAN 10:28. Every tag the row ever held is seen on it: the imported one of a release fact, one a later tag replaced, one that went
with a second import or with a merge taken back; an imported row's withdrawal does not end with any of them. A tag told only after the latest withdrawal, by CI, exact, ends it as before."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

T = 1_700_000_000
W = ("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})


class Seen(unittest.TestCase):


    def test_a_native_row_is_as_before(self):
        t = XT(8)
        t.do(*W)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": "a" * 8, "acceptance_verified_sha": "m" * 40})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(t.stage, 7)


if __name__ == "__main__":
    unittest.main()
