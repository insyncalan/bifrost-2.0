"""P2 done box 2 (X.6 replaced): every state of rules/transitions.json is reachable, no dead end, the only end states are 6 Released and Reverted after release.
smoke.sh runs this module as its route test."""
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())


class Routes(unittest.TestCase):
    def test_every_state_reachable_and_only_6_and_reverted_end(self):
        p = subprocess.run(["node", "xstate/routes.mjs"], cwd=ROOT / "engine", capture_output=True, text=True)
        out = json.loads(p.stdout)
        self.assertEqual((p.returncode, out["unreachable"], out["dead_ends"]), (0, [], []))
        self.assertEqual(sorted(out["final"]), ["6", "REV"])
        self.assertEqual(sorted(out["reachable"]), sorted(RULES["states"]))


if __name__ == "__main__":
    unittest.main()
