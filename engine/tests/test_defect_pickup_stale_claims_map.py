"""Row 2396 (Bifrost Defect): the pickup claims map went stale when the KV row owner changed (1612 and 1626 skipped: "claim lead parker is not the KV row owner stark").
A row that has an owner takes its claim lead from the KV owner; the hand-made map is read only for a row with none. Nothing real is read: fake readers from test_pickup_inputs."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
import pickup_inputs as pi  # noqa: E402
from tests.test_defect_2131 import decide, good_docs, rows_ready, rows_with  # noqa: E402
from tests.test_pickup_inputs import Src  # noqa: E402


class StaleMap(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.co = {"bifrost": self.d, "clark": self.d}

    def claims(self, mapowner, kvowner):
        files, _n = pi.build(["10"], {"10": mapowner} if mapowner is not None else {}, Src(rows=rows_with(r10=kvowner)), self.co)
        return files["claims"]["10"]

    def test_kv_owner_wins_over_stale_map_entry(self):
        """AP1: map parker, KV owner stark: the claim lead is stark, and the real pickup path picks the row (no skip line)"""
        self.assertEqual(self.claims("parker", "stark"), ["stark"])
        rows = rows_ready(r10="stark")
        files, _n = pi.build(["10"], {"10": "parker"}, Src(rows=rows_with(r10="stark"), docs=good_docs("10")), self.co)
        out = decide(rows, ["10"], files)
        self.assertEqual(files["claims"]["10"], ["stark"])
        self.assertNotIn("is not the KV row owner", " ".join(str(o.get("reason") or o.get("skipped") or "") for o in out))

    def test_no_kv_owner_uses_map(self):
        """AP2: no KV owner (none, blank): the map entry is the lead"""
        for k in (None, "", "  "):
            with self.subTest(k=k):
                self.assertEqual(self.claims("parker", k), ["parker"])

    def test_a_kv_owner_that_is_not_one_name_does_not_replace_the_map(self):
        self.assertEqual(self.claims("parker", "two names"), ["parker"])


if __name__ == "__main__":
    unittest.main()
