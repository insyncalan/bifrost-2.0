"""26-11, Lang (job tf1): the lint guard of MIGRATED, core.mjs:1059 on 6b2bbf9: `if (!s.legacy && s.lint) throw new Refused("the ticket already has gate evidence ...")`.
Report: leads/Lang-tf1-6b2bbf9-26-11.md. Engine level (xhelpers.XE); scratch state only.

Why: mutant F1 of item7_4/mutants.txt ("N1 fixed: MIGRATED only on an importer row"; N1 is the 7.4 pack's own defect label, built as CHECKLIST.md:239
"MIGRATED only on a row the importer created with nothing of its own", now core.mjs:1057) swaps :1059 for `if (s.body_hash !== "legacy") throw`. :1057 already
refuses that, so on 6b2bbf9 F1 is the same as deleting :1059, as are c1 and m3 (`if (false) throw`). All three SURVIVED the 7.4 test and the suite
(leads/Lang-m74-b-6b2bbf9-26-11.md): test_I11_5's own cases are refused first by :1057, and its regex takes either message.

The only road to :1059 on 6b2bbf9 (read, then run): a row the importer made (CREATED hash "legacy", no points), imported at old 7 or 8, given its merge
fact (imported merge; for old 7 the merge fact ends `legacy`, for old 8 the next gate event does, machine.mjs:135), then a REVIEW_APPROVE on the hash
"legacy" (a lint), then a second MIGRATED. :1057 lets it by (`s.imported && !s.legacy && s.merged.imported`); only :1059 refuses it.
Pinned: that MIGRATED is refused with the :1059 words, and the stored row is unchanged (the import would otherwise drop the imported merge and the lint
would sit under a typed stage). RULING: 7.1 / CHECKLIST.md:239 (built, FINAL as written there); no provisional ruling touched.
Expected: green at 6b2bbf9; red with F1, c1 (= m3) applied to core.mjs:1059."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.common import Rejected  # noqa: E402
from xhelpers import XE  # noqa: E402
from bifrost.xengine import view  # noqa: E402

GUARD = "the ticket already has gate evidence: it cannot be imported over it"


class Row:
    def __init__(self):
        self.st, self.ts = None, 1_700_000_000
        self.do("Head", {"kind": "CREATED", "hash": "legacy", "points": []})

    def do(self, by, ev):
        self.ts += 60
        self.st = XE.decide(self.st, by, ev, self.ts)
        return self

    def refused(self, by, ev):
        before = json.dumps(self.st, sort_keys=True)
        try:
            self.do(by, ev)
        except Rejected as r:
            self.ts -= 60
            assert json.dumps(self.st, sort_keys=True) == before, "a refused event changed the stored state"
            return r.reason
        return None

    @property
    def s(self):
        return view(self.st)


def mig(old, src="PR 7 merged"):
    return {"kind": "MIGRATED", "row": 1500, "legacy": {"stage": old, "src": src}, "source": {"file": "t"}}


def merged_import(old, final):
    r = Row().do("Head", mig(old))
    r.do("Head", {"kind": "MERGE_FACT_IMPORTED", "pr": 7, "source": {}, "final": final})
    return r


def lint(r):
    return r.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "legacy", "actor": "fde-2", "lint_ok": True})


class MigratedOverALint(unittest.TestCase):
    CASES = [(7, True), (7, False), (8, True), (8, False)]      # old 7 Merged (new 6), old 8 Released (new 7); final or not

    def test_control_the_same_row_without_a_lint_is_imported_again(self):      # :1057 lets this road by; green at 6b2bbf9 with or without :1059
        for old, final in self.CASES:
            r = merged_import(old, final)
            self.assertIsNone(r.refused("Head", mig(old)), (old, final))
            self.assertIsNotNone(r.s["legacy"], (old, final))

    def test_a_lint_on_an_imported_merged_row_stops_a_second_import(self):
        for old, final in self.CASES:
            r = lint(merged_import(old, final))
            self.assertIsNone(r.s["legacy"], (old, final))                    # the road: imported, legacy ended, the merge is the imported one
            self.assertTrue(r.s["merged"] and r.s["merged"]["imported"], (old, final))
            self.assertEqual(r.s["lint"]["hash"], "legacy", (old, final))
            before = json.dumps(r.st, sort_keys=True)
            for again in (old, 3, 0):
                why = r.refused("Head", mig(again))
                self.assertEqual(why, GUARD, (old, final, again))             # the :1059 words, not :1057's
                self.assertEqual(json.dumps(r.st, sort_keys=True), before, (old, final, again))

    def test_a_signed_ready_check_too(self):
        r = lint(merged_import(7, True))
        r.do("Product Manager", {"kind": "READY_SIGNED", "hash": "legacy"})
        stage = r.s["stage"]
        self.assertEqual(r.refused("Head", mig(4)), GUARD)
        self.assertEqual(r.s["stage"], stage)
        self.assertTrue(r.s["merged"]["imported"])
        self.assertEqual(r.s["lint"]["ready_hash"], "legacy")


if __name__ == "__main__":
    unittest.main()
