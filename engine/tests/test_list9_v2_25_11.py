"""25-11 05:13, Lang's list 9 v2, MAY GO: 5 (ledger-rewrite-plan:131 'Editing the points after approval voids it'): POINTS_EDITED, NEWER_STAMP_OTHER_HASH and POINT_MARKED_PROPOSAL end the read, wherever the row stands;
12 (S4, a builder put in place) was built and taken out: see test_reader_0550_25_11. LIMIT: these events end the read only; the scan and the checks are of the head (no line says they go)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

H = 3600


class Points(unittest.TestCase):
    def test_the_read_of_the_points_before_does_not_come_back(self):
        for kind in ("POINTS_EDITED", "NEWER_STAMP_OTHER_HASH", "POINT_MARKED_PROPOSAL", "POINTS_VERSION_CHANGED"):
            for first in (None, {"kind": "BUILDER_RELEASED"}):
                t = XT(6)
                t.do("Head", dict(first)) if first else None
                by = (XE.signers.get(kind) or ["FDE"])[0]
                self.assertIsNone(t.refused(by, {"kind": kind}), kind)
                self.assertIsNone(t.s["read"], (kind, first))
                h = t.s["body_hash"]
                for who, ev in (("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": h}), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": h}),
                                ("CI", {"kind": "CI_SCAN_GREEN", "head": H1}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})):
                    t.refused(who, ev)
                self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), (kind, first))

    def test_a_merged_row_keeps_what_it_was_merged_on(self):
        for kind in ("POINTS_EDITED", "POINT_MARKED_PROPOSAL"):
            t = XT(8)
            t.refused((XE.signers.get(kind) or ["FDE"])[0], {"kind": kind})
            self.assertEqual(t.stage, 7, kind)


if __name__ == "__main__":
    unittest.main()
