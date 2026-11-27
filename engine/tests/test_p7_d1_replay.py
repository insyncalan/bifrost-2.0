"""tools/replay_p7_d1.py: replay merge_path.engine_events over collector events (JSON lines) and print one JSON line per merge.
The fixture is SYNTHETIC: built from the values recorded in docs/p7-merge/done.json D1 for clark#2507 and #2515, not the raw collector events (those are not on disk).
Run: cd engine && python3 -m unittest tests.test_p7_d1_replay"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "..", "tools", "replay_p7_d1.py")
FIX = os.path.join(HERE, "fixtures", "p7_d1", "synthetic_from_done_json.jsonl")


def run(*files):
    p = subprocess.run([sys.executable, "-I", SCRIPT, *files], capture_output=True, text=True)
    return p.returncode, [json.loads(x) for x in p.stdout.splitlines()], p.stderr


class Replay(unittest.TestCase):
    def test_two_merges_one_line_each(self):
        rc, rows, _ = run(FIX)
        self.assertEqual(rc, 0)
        self.assertEqual([r["pr"] for r in rows], ["2507", "2515"])
        self.assertEqual(rows[0], {"pr": "2507", "merge_sha": "3c797b05f32c7c3c7d83bc17eddf58d6f0bc548a", "tree": "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4",
                                   "tested_sha": "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c", "outside_pipeline": False, "sha_mismatch": False})
        self.assertEqual(rows[1]["tested_sha"], "0e3ea8027ca1ab60f708b33f5ab2685792160354")

    def test_draft_that_did_not_pass_is_flagged(self):
        evs = [json.loads(x) for x in open(FIX)]
        evs = [e for e in evs if not (e["name"] == "MERGIFY_RESULT" and e["ticket"] == "2515")]
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "e.jsonl")
            open(f, "w").write("\n".join(json.dumps(e) for e in evs))
            _, rows, _ = run(f)
        self.assertEqual([(r["pr"], r["outside_pipeline"], r["sha_mismatch"], r["tested_sha"]) for r in rows], [("2507", False, False, "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c"), ("2515", True, True, None)])

    def test_two_files_are_one_stream_and_bad_input_fails(self):
        with tempfile.TemporaryDirectory() as d:
            bad = os.path.join(d, "bad.jsonl")
            open(bad, "w").write("not json\n")
            rc, rows, err = run(bad)
            self.assertNotEqual(rc, 0)
            self.assertEqual(rows, [])
            self.assertTrue(err)
            rc, rows, _ = run(FIX, FIX)
            self.assertEqual(rc, 0)
            self.assertEqual(len(rows), 4)
        self.assertNotEqual(run()[0], 0)


if __name__ == "__main__":
    unittest.main()
