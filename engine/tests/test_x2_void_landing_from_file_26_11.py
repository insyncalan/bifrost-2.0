"""X.2 A2 (Wanda 26-11 07:37, WO-M22713 (1)): "configuration and gate approval, incl. core.mjs:368, follow the gate file". Hawkeye 26-11.
Lang's test_lang_x2_regions_26_11.py pins the config (`reached`) and the regions' approval (gateApproved). This file pins the third place the
ruling names: applyVoid's landing (core.mjs:368 at b6682c5), which clears what the gate guarding the step out of the landing stage had recorded.
That gate is the one whose FILE stage_to is to_stage + 1, not the one of the GATE_REACHED table (core.mjs:10).
A copy of rulesets/ with READ.json stage_to 5 -> 6 (as Lang's A2); applyVoid is called directly (pure, no partial-row setup needed):
  - REQUIRED_CHECK_RED at stage 5 (PT_MAP_CI line to_stage 3, MERGE_ARGOS line to_stage 4): the gate reached at 5 is cleared. Files as shipped: READ (read, merge_state
    gone). Copy: no gate's file says 5, READ's evidence stays.
  - PART_COUNT_CHANGED at stage 6 (MERGE_ARGOS line, to_stage 5): the gate reached at 6 is cleared. Files as shipped: MERGE_ARGOS only (clears
    nothing), READ's evidence stays. Copy: READ is reached at 6, its evidence goes.
LIMIT (ruled): the derived stage does not follow the gate file (core.mjs:10 GATE_REACHED, deriveChain hand code); not asserted here."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
X = ROOT / "xstate"
PROBE = """
import { generateConfig, loadRulesets } from "%s";
import { applyVoid, newContext } from "%s";
const cfg = generateConfig(loadRulesets(process.argv[1]));
const rs = { gates: cfg.gates, cfg: cfg.cfg };
const out = { problems: cfg.problems, reached: Object.fromEntries(Object.entries(cfg.gates).map(([g, r]) => [g, r.reached])) };
for (const [stage, ev] of [[5, "REQUIRED_CHECK_RED"], [6, "PART_COUNT_CHANGED"]]) {
  const s = { ...newContext(), stage, read: { actor: "reader-1" }, merge_state: { head: "a" } };
  const hits = applyVoid(s, rs, [ev], 1, {});
  out[ev] = { hits: hits.map((h) => [h[0], h[2].to_stage]), read: s.read, merge_state: s.merge_state };
}
console.log(JSON.stringify(out));
""" % ((X / "generate.mjs").as_uri(), (X / "core.mjs").as_uri())


def run(d):
    p = subprocess.run(["node", "--input-type=module", "-e", PROBE, str(d)], cwd=X, capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


class VoidLandingFollowsTheGateFile(unittest.TestCase):
    def copy(self, stage_to=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for f in (ROOT / "rulesets").glob("*.json"):
            shutil.copy(f, tmp / f.name)
        if stage_to is not None:
            r = json.loads((tmp / "READ.json").read_text())
            r["stage_to"] = stage_to
            (tmp / "READ.json").write_text(json.dumps(r))
        return tmp

    def test_files_as_shipped(self):
        got = run(self.copy())
        self.assertEqual((got["problems"], got["reached"]["READ"], got["reached"]["MERGE_ARGOS"]), ([], 5, 6))
        self.assertEqual(got["REQUIRED_CHECK_RED"], {"hits": [["PT_MAP_CI", 3], ["MERGE_ARGOS", 4]], "read": None, "merge_state": None})
        self.assertEqual(got["PART_COUNT_CHANGED"], {"hits": [["MERGE_ARGOS", 5]], "read": {"actor": "reader-1"}, "merge_state": {"head": "a"}})

    def test_read_stage_to_6_moves_what_the_landing_clears(self):
        got = run(self.copy(6))
        self.assertEqual((got["problems"], got["reached"]["READ"], got["reached"]["MERGE_ARGOS"]), ([], 6, 6))
        self.assertEqual(got["REQUIRED_CHECK_RED"], {"hits": [["PT_MAP_CI", 3], ["MERGE_ARGOS", 4]], "read": {"actor": "reader-1"}, "merge_state": {"head": "a"}},
                         "to_stage 4: no gate's file says 5 now, READ's evidence stays (core.mjs applyVoid landing reads the file's stage_to)")
        self.assertEqual(got["PART_COUNT_CHANGED"], {"hits": [["MERGE_ARGOS", 5]], "read": None, "merge_state": None},
                         "to_stage 5: READ.json says READ is reached at 6, so its evidence goes")


if __name__ == "__main__":
    unittest.main()
