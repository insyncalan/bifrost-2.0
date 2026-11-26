"""25-11 13:18, Jarvis (M21090 no. 3), plan box X.2 (PLAN-MAP-1300 3: "one assert"): the `regions` the generator writes are the parallel regions of the built machine, in its order, and the gates of the
rule files. Asked, not used: machine.mjs builds its regions from GATE_ORDER, so a `regions` of its own words would tell a reader of the config something that does not run."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bifrost import common  # noqa: E402


def node(*args):
    return json.loads(subprocess.run(["node", *args], cwd=ROOT / "xstate", capture_output=True, text=True, check=True, timeout=60).stdout)


class Regions(unittest.TestCase):
    def test_the_configs_regions_are_the_machines_and_the_files(self):
        told = node("generate.mjs")
        built = node("--input-type=module", "-e", "import { buildMachine } from './machine.mjs'; const b = buildMachine(); console.log(JSON.stringify({ type: b.machine.config.type, id: b.machine.id, "
                     "regions: Object.keys(b.machine.config.states), config: b.config.regions }))")
        files = [json.loads(p.read_text()).get("gate") for p in (ROOT / "rulesets").glob("*.json")]
        self.assertEqual((told["id"], told["type"], told["regions"]), (built["id"], built["type"], built["regions"]))
        self.assertEqual((built["type"], built["config"], told["regions"]), ("parallel", built["regions"], list(common.GATE_ORDER)))
        self.assertEqual(sorted(told["regions"]), sorted(g for g in files if g))


if __name__ == "__main__":
    unittest.main()
