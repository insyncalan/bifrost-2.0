"""25-11 13:01, Jarvis (M21052) on Cap's read of 1692807 (importer 1): the importer's EXACT_RELEASE took a newline at the end and the digits of other scripts, the engine's EXACT_TAG (core.mjs) does not.
Such a row was given the fact of a tag 'v1.3.3\\n' that the engine then called not exact. Now it gets no release fact: a tagged old 8 with a merged PR comes in at Merged (6), listed with its words; one without a merged PR gets no evidence:
it stands at the imported stage with 'no gate evidence yet' and drops at its first event of our own, listed too (as release 1.3 always did). READING (the safe side): the row is not refused and not skipped (REAL_RELEASE is as it was), its release is kept as it stands."""
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

ROW = {"row": 900, "stage": 8, "release": "1.3.3", "owner": "x", "pr": 5, "src": "s", "tagged": True}
ODD = ("1.3.3\n", "１.３.３", "1.3.٣", "１.3.3", "1.３.3", "1.3.3\r", "1.3.3 ", " 1.3.3", "1.3", "v1.3.3", "x1.3.3", "1.3.3-rc1", "1x3.3", "1.3x3", "1..3", ".1.3", "1.3.")
SIX = "stage 8 but not tagged with an exact release: the evidence supports stage 7 only"


class Exact(unittest.TestCase):
    def test_the_importer_is_as_strict_as_the_engine(self):
        for rel in ("1.3.3", "10.20.30", "0.0.0", *ODD):
            t = XT(7)
            t.do("CI", {"kind": "TAG_OBSERVED", "name": "v" + rel})
            for pr in (5, None):
                facts, why = importer.evidence_for(dict(ROW, release=rel, pr=pr))
                self.assertEqual(any(f["kind"] == "RELEASE_FACT_IMPORTED" for f in facts), t.s["tag"]["exact"], (rel, pr, why))

    def test_a_row_that_is_not_exact_has_its_words(self):
        for rel in ODD:
            self.assertEqual(importer.evidence_for(dict(ROW, release=rel)), ([{"kind": "MERGE_FACT_IMPORTED", "pr": 5, "source": {"field": "pr", "of": "s"}, "final": True}], SIX), rel)
            self.assertEqual(importer.evidence_for(dict(ROW, release=rel, pr=None)), ([], "no merged PR in the row (pr and prs hold none)"), rel)

    def test_the_import_of_such_a_row(self):
        for rel in ("1.3.3\n", "１.３.３"):
            con = db.migrate(db.connect())
            got = importer.import_rows(con, [dict(ROW, release=rel), dict(ROW, row=901, release=rel, pr=None)], "f", 1_700_000_000, XE)
            self.assertEqual((got["imported"], got["rejected"], got["evidence"]), (2, [], {"MERGE_FACT_IMPORTED": 1}), rel)
            self.assertEqual(got["no_full_evidence"], [("900", SIX), ("901", "no merged PR in the row (pr and prs hold none)")], rel)
            s = view(ledger.load_state(con, "900"))
            self.assertEqual((s["stage"], s["tag"], s["release"]), (6, None, rel))
            t = view(ledger.load_state(con, "901"))
            self.assertEqual((t["stage"], t["tag"], t["merged"], t["blocked_by"]), (7, None, None, "imported from the old ledger at stage 7 (old stage 8) (s): no gate evidence yet"), rel)
            self.assertEqual(importer.verify(con, [dict(ROW, release=rel)], XE)["rebuilt_equal"], True)

    def test_the_old_fact_of_such_a_tag_still_folds_and_is_not_exact(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [dict(ROW)], "f", 1_700_000_000, XE)
        e = con.execute("SELECT seq, event FROM events WHERE event LIKE '%RELEASE_FACT_IMPORTED%'").fetchone()
        ev = json.loads(e["event"])
        self.assertTrue(re.fullmatch(r"v1\.3\.3", ev["tag"]))
        st = None
        for x in con.execute("SELECT event, signed_by, ts FROM events ORDER BY seq"):
            y = json.loads(x["event"])
            st = XE.decide(st, x["signed_by"], dict(y, tag="v1.3.3\n") if y["kind"] == "RELEASE_FACT_IMPORTED" else y, x["ts"], fold=True)
        self.assertEqual((view(st)["stage"], view(st)["tag"]["exact"]), (6, False))


if __name__ == "__main__":
    unittest.main()
