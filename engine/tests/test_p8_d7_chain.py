"""P8 done item D7, end to end: the hourly script reads a merge (stub http, the fixtures of tests.test_p9a_merge_facts_wire), Dum-E's replay writes it into a ledger,
and the real command `python3 release/cut_snapshot.py --ledger ...` builds the cut snapshot from that ledger alone, with no request and no rows file.
LIMIT: the GitHub answers are fixtures (shapes from the API docs); a real hour on the tower is not run here.
Run: cd engine && python3 -m unittest tests.test_p8_d7_chain"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
from bifrost import dume, hourly  # noqa: E402
from tests import test_p9a_merge_facts_wire as W  # noqa: E402

LAST = ["--last-tag", "v1.0.0", "--last-sha", "0" * 40, "--last-date", W.z(W.NOW - 86400)]


class SameTree(W.Http):
    """The draft's head has the tree of the merge commit: what a queue merge really gives."""
    def __call__(self, method, url, headers, data=None):
        if url.endswith("/git/commits/" + W.T):
            self.calls.append((method, url))
            return 200, None, {"sha": W.T, "tree": {"sha": W.TREE}}
        return super().__call__(method, url, headers, data)


class TheChain(unittest.TestCase):
    def snapshot(self, http):
        """(exit code, snapshot or None, stderr) of the real command on a ledger filled by one hourly run and the replay."""
        with tempfile.TemporaryDirectory() as d:
            p = {k: os.path.join(d, k) for k in ("ledger", "drift", "shadow", "state", "out")}
            args = ["--ledger", p["ledger"], "--drift-log", p["drift"], "--shadow", p["shadow"], "--state", p["state"], "--repos", W.REPO, "--owner", "o"]
            self.assertEqual(hourly.main(args, http=http, env={"BIFROST_GH_TOKEN": "tok"}, now=lambda: W.NOW), 0)
            gw = dume.Gateway(p["ledger"], now=lambda: W.NOW)
            try:
                gw.replay()
            finally:
                gw.close()
            r = subprocess.run([sys.executable, "release/cut_snapshot.py", "--out", p["out"], "--ledger", p["ledger"], "--repo", W.REPO, *LAST],
                               cwd=str(ENGINE), capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
            return r.returncode, json.load(open(p["out"])) if os.path.exists(p["out"]) else None, r.stderr

    def test_1_a_queue_merge_read_by_the_hourly_script_is_green_in_the_snapshot_built_from_the_ledger(self):
        code, snap, err = self.snapshot(SameTree())
        self.assertEqual(code, 0, err)
        self.assertEqual(snap["sources"], ["ledger: bifrost.merged.rows", "ledger: CUT_READY and EPIC_SPLIT events"])
        m, c = snap["merges"][0], snap["main"][0]
        self.assertEqual((m["row"], m["pr"], m["merge_sha"], m["files"], m["merged_by"], m["ledger_known"]), ("12", 7, W.M, ["engine/a.py", "docs/b.md"], W.BOT, True))
        self.assertEqual((c["sha"], c["mergify"], c["tested_sha"], c["draft_pr"]), (W.M, "success", W.T, 9001))

    def test_2_trees_that_differ_are_not_green_and_a_merge_by_a_person_is_not_green(self):
        code, snap, err = self.snapshot(W.Http())                       # the wire fixture as it is: the draft's tree is another tree
        self.assertEqual((code, snap["main"][0]["mergify"]), (0, None), err)
        self.assertIn("trees differ", snap["main"][0]["why"])
        code, snap, err = self.snapshot(W.Http(by="a-person"))
        self.assertEqual((code, snap["main"][0]["mergify"]), (0, None), err)
        self.assertIn("person", snap["main"][0]["why"])

    def test_3_files_that_were_not_read_stop_the_snapshot_not_checked_is_not_a_pass(self):
        code, snap, err = self.snapshot(W.Http(fail=["/pulls/7/files"]))
        self.assertEqual((code, snap), (2, None))
        self.assertIn("files not read", err)
        self.assertIn("7", err)


if __name__ == "__main__":
    unittest.main()
