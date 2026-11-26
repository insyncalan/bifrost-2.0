"""26-11, Lang: plan box X.2 at 6b2bbf9, the regions point. The tick read found it missing
(leads/Lang-tick-X.2-6b2bbf9-26-11.md; skeptic leads/Lang-tick-skeptic-6b2bbf9-26-11.md, X.2 F1 and F3). Scratch copies of the rule files only.

Box (docs/bifrost-2.0-build-plan-24-11.md:177): "Generator xstate/generate.mjs: rulesets/*.json to one machine config (stages, gates as
parallel regions, guards, ...)". [W] below marks every assert that rests on the box words "rulesets/*.json to one machine config".

ApprovalStageFromTheFiles
  A1 (green on 6b2bbf9) [W]: the generated gates[g].reached of each gate is the file's stage_to. They are equal for all 8 gates today
     (core.mjs:10 GATE_REACHED and the 8 files). Kills mutant R (generate.mjs:83 `reached: 99`), which was GREEN on the full suite (2121 OK).
     The reading "approval stage = stage_to" is the comment at core.mjs:9 ("the stage a gate has reached once it has approved"); no ruling
     states it in words: QUESTION FOR THE HEAD if the approval stage is meant to be another key.
  A2 (RED on 6b2bbf9, that is the NO) [W]: READ.json stage_to 5 -> 6 in a temp copy, loaded the way generate.mjs and the worker load it
     (`node generate.mjs <dir>`, loadRulesets(BIFROST_RULESETS) at worker.mjs:10). Then (a) the generated config says READ is reached at 6 and
     (b) the running machine keeps READ open at stage 5 and approves it at 6. On 6b2bbf9 both fail: generate.mjs:83 writes GATE_REACHED[g]
     (core.mjs:10), and the guards `reached`/`below` (machine.mjs:173-174) call gateApproved (core.mjs:292-293), which reads GATE_REACHED and
     ignores the param p.stage the region passes (machine.mjs:162-163).
     QUESTION FOR THE HEAD: the test changes one gate's stage_to only; the derived stage (core.mjs:80-122 deriveChain) still reaches 5 by
     hand code, so the row is "at 5 with READ open". The box does not say whether a file may move the stage a gate approves at without the
     stages moving too (tick read, "stages" row). If the Head narrows the box to what is built, A2 goes, A1 stays.

RegionsAreTheFilesGates (replaces test_xstate_x5.py:309, whose `list(ALL)[:0] or list(XT().regions)` compares the regions with themselves
and cannot fail; skeptic X.2 F3)
  R1 (green on 6b2bbf9) [W]: from a temp copy of the files: the set of `gate` names in the files == the generated config's `regions` (as a
     set, no repeats) == the regions of the machine running on that copy, in the config's order. Kills mutant D (machine.mjs:180 drops the
     TAG region) and mutant D2 (generate.mjs:113 writes regions without TAG).
  R2 (green on 6b2bbf9): the door that ties the SET of regions to the files (skeptic X.2 F1, generate.mjs:53-54, machine.mjs:56): a copy
     without TAG.json does not build, and says "missing ruleset TAG". No region order is asserted against the files: no ruling names one.
Expected on 6b2bbf9: A2 fails (2 asserts: the config and the machine); A1, R1, R2 pass."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import XT  # noqa: E402

RULES = ROOT / "rulesets"


def gate_files(d):
    return {json.loads(p.read_text())["gate"]: json.loads(p.read_text()) for p in sorted(Path(d).glob("*.json")) if p.name != "schema.json"}


def generate(d):
    """The generated config for the files in d, by the generator's own command line (generate.mjs: `node generate.mjs [rulesets-dir]`)."""
    p = subprocess.run(["node", "generate.mjs", str(d)], cwd=ROOT / "xstate", capture_output=True, text=True, timeout=60)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None), p.stderr


class Copy(unittest.TestCase):
    def copy(self, change=None, drop=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for f in RULES.glob("*.json"):
            if f.name != drop:
                shutil.copy(f, tmp / f.name)
        for name, fn in (change or {}).items():
            r = json.loads((tmp / name).read_text())
            fn(r)
            (tmp / name).write_text(json.dumps(r))
        return tmp

    def engine(self, d):
        x = XEngine(rulesets_dir=d)
        self.addCleanup(x.close)
        return x


class ApprovalStageFromTheFiles(Copy):
    def test_a1_each_gates_approval_stage_in_the_config_is_its_files_stage_to(self):
        tmp = self.copy()
        rc, cfg, err = generate(tmp)
        self.assertEqual(rc, 0, err)
        files = gate_files(tmp)
        self.assertEqual({g: cfg["gates"][g]["reached"] for g in files}, {g: r["stage_to"] for g, r in files.items()})

    def test_a2_a_changed_stage_to_changes_the_config_and_the_running_machine(self):
        def later(r):
            r["stage_to"] = 6
        tmp = self.copy({"READ.json": later})
        rc, cfg, err = generate(tmp)
        self.assertEqual((rc, cfg["problems"]), (0, []), err)
        x = self.engine(tmp)
        at5, at6 = XT(5, engine=x), XT(7, engine=x)                     # reach() step 7 is stage 6 (renumber, 24-11)
        self.assertEqual((at5.stage, at6.stage), (5, 6))
        got = {"config READ.reached": cfg["gates"]["READ"]["reached"], "READ at stage 5": at5.regions["READ"], "READ at stage 6": at6.regions["READ"],
               "PT_MAP_CI at stage 5": at5.regions["PT_MAP_CI"]}
        self.assertEqual(got, {"config READ.reached": 6, "READ at stage 5": "open", "READ at stage 6": "approved", "PT_MAP_CI at stage 5": "approved"},
                         "READ.json says READ approves at 6: the config and the machine must say so (plan :177, 'rulesets/*.json to one machine config')")


class RegionsAreTheFilesGates(Copy):
    def test_r1_the_files_gates_are_the_configs_regions_and_the_machines(self):
        tmp = self.copy()
        rc, cfg, err = generate(tmp)
        self.assertEqual(rc, 0, err)
        files = sorted(gate_files(tmp))
        self.assertEqual(len(files), 8, "eight gate files")
        self.assertEqual(sorted(cfg["regions"]), files, "the config's regions are the files' gates, no more, no fewer")
        self.assertEqual(len(set(cfg["regions"])), len(cfg["regions"]), "no region twice")
        running = list(XT(engine=self.engine(tmp)).regions)
        self.assertEqual(running, cfg["regions"], "the running machine has the config's regions, in its order")

    def test_r2_a_missing_gate_file_stops_the_build(self):
        tmp = self.copy(drop="TAG.json")
        p = subprocess.run(["node", "generate.mjs", str(tmp)], cwd=ROOT / "xstate", capture_output=True, text=True, timeout=60)
        # stderr, not the JSON: on exit(1) node may cut the piped stdout at 8192 bytes (seen 26-11 under load)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("no gate file for TAG", p.stderr)                   # moved with Jarvis 11:03/11:23 (R4, Lang's own test)
        with self.assertRaises(RuntimeError) as e:
            self.engine(tmp)
        self.assertIn("missing ruleset TAG", str(e.exception))


if __name__ == "__main__":
    unittest.main()
