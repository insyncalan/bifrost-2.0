"""W2-1 gaps: the row count, the removed events and states absent from the file itself, and the xstate side reading the same file."""
import json
import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILE = ROOT / "rules" / "transitions.json"
RULES = json.loads(FILE.read_text())

# 31 at #404, +1 at #425, +1 at #448, +2 at #485 (PICKUP_REQUESTED, BRANCH_CREATED), +1 T39 (READY_CHECK_PASSED at stage 1, the re-derive), +1 T40 (QA_TIMEOUT, 3 to 1), +1 T41 (RELEASE_PUBLISHED from the pipeline, stays 5), +1 T42 (MERGED_EXTERNAL, to 5), +1 T25 (the drop decision, 4R held to 1)
ROWS_NOW = 40


class FileShape(unittest.TestCase):
    def test_row_count_and_unique_ids(self):
        ids = [r["id"] for r in RULES["rows"]]
        self.assertEqual(len(ids), ROWS_NOW)
        self.assertEqual(len(set(ids)), len(ids))

    def test_removed_events_are_in_no_row(self):
        used = {r["event"] for r in RULES["rows"]}
        for ev in ("BUILD_REASSIGNED", "QA_CHECK_RERUN", "RISK_RAISED", "READY_ASSESSMENT_RESULT", "REWORK_QUEUE_OVER_LIMIT"):
            self.assertNotIn(ev, used)
            self.assertNotIn(ev, FILE.read_text())

    def test_removed_states_are_not_states(self):
        names = {k: v for k, v in RULES["states"].items()}
        for k, v in names.items():
            self.assertNotRegex(v.lower(), r"done.?check|revert")
        refs = {s for r in RULES["rows"] for s in r["from"]} | {r["to"] for r in RULES["rows"] if r["to"] != "="}
        self.assertLessEqual(refs, set(names))

    def test_no_row_repeats_a_stop_from_state_2(self):
        stops = [r for r in RULES["rows"] if r["event"] == "BUILD_STOPPED"]
        self.assertEqual(len(stops), 1)


class Xstate(unittest.TestCase):
    def run_routes(self, env=None):
        e = dict(os.environ)
        e.update(env or {})
        return subprocess.run(["node", "routes.mjs"], cwd=ROOT / "engine" / "xstate", capture_output=True, text=True, env=e)

    def test_machine_counts_the_rows_of_the_file(self):
        p = self.run_routes()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["rows"], len(RULES["rows"]))

    def test_machine_follows_the_file_it_is_pointed_at(self):
        import tempfile
        cut = dict(RULES, rows=RULES["rows"][:-1])
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "t.json"
            f.write_text(json.dumps(cut))
            p = self.run_routes({"BIFROST_TRANSITIONS": str(f)})
            self.assertEqual(json.loads(p.stdout)["rows"], len(RULES["rows"]) - 1, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
