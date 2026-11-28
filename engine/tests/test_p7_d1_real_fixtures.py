"""P7 D1: replay the REAL raw reads in tests/fixtures/d1_real_27_11 (clark#2507 and #2515, 27-11) with tools/replay_p7_d1_raw.build() and merge_path.engine_events, and pin the known values.
The fixture files are the real Dum-E replies; nothing here is built in a temp dir.
Run: cd engine && python3 -m unittest tests.test_p7_d1_real_fixtures"""
import glob
import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures", "d1_real_27_11")
TOOL = os.path.join(HERE, "..", "..", "tools", "replay_p7_d1_raw.py")

_spec = importlib.util.spec_from_file_location("replay_p7_d1_raw", TOOL)
replay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(replay)
from bifrost import merge_path  # noqa: E402

WANT = {
    "2507": {"merge_sha": "3c797b05f32c7c3c7d83bc17eddf58d6f0bc548a", "tree": "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4",
             "tested_sha": "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c", "head_sha": "0af2475d"},
    "2515": {"merge_sha": "d7648cf079a957ca855059f7174f4d2deffa1a8c", "tree": "334c4f9bb453575174833b12482e80d38cde7c86",
             "tested_sha": "0e3ea8027ca1ab60f708b33f5ab2685792160354", "head_sha": "31775767"},
}


def replay_all(d=FIX):
    with open(os.path.join(d, "trees.json"), encoding="utf-8") as f:
        trees = json.load(f)["trees"]
    out = {}
    for p in sorted(glob.glob(os.path.join(d, "pr_get_*.out"))):
        n, sha, tree, ev = replay.build(d, p, trees)
        merged = [e for e in merge_path.engine_events(ev) if e["type"] == "MERGED"][0]
        out[n] = {"sha": sha, "tree": tree, "ev": ev, "merged": merged}
    return out


class RealFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = replay_all()

    def test_two_merges_found(self):
        self.assertEqual(sorted(self.r), ["2507", "2515"])

    def test_known_values(self):
        for pr, w in WANT.items():
            with self.subTest(pr=pr):
                r = self.r[pr]
                self.assertEqual(r["sha"], w["merge_sha"])
                self.assertEqual(r["tree"], w["tree"])
                m = r["merged"]
                self.assertEqual(m["tested_sha"], w["tested_sha"])
                self.assertIs(m["outside_pipeline"], False)
                self.assertIs(m["sha_mismatch"], False)

    def test_pr_head_is_second_parent(self):
        for pr, w in WANT.items():
            with self.subTest(pr=pr):
                ev = self.r[pr]["ev"]
                self.assertEqual(len(ev[0]["head_sha"]), 40)
                self.assertTrue(ev[0]["head_sha"].startswith(w["head_sha"]))
                self.assertEqual(ev[-1]["head_sha"], ev[0]["head_sha"])

    def test_merged_event_is_merged_with_merge_sha(self):
        for pr, w in WANT.items():
            with self.subTest(pr=pr):
                m = self.r[pr]["merged"]
                self.assertEqual(m["type"], "MERGED")
                self.assertEqual(self.r[pr]["ev"][-1]["evidence"], w["merge_sha"])

    def test_tested_sha_full_sha_is_in_fixture_commit(self):
        for pr, w in WANT.items():
            with self.subTest(pr=pr):
                with open(os.path.join(FIX, "commit_get_%s.out" % w["tested_sha"][:8]), encoding="utf-8") as f:
                    self.assertEqual(json.loads(f.read())["detail"]["sha"], w["tested_sha"])


if __name__ == "__main__":
    unittest.main()
