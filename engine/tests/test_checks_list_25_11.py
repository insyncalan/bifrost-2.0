"""25-11 13:02, Jarvis (M21057) on Cap's read of 1692807 (rules 4a): a gate file with required_checks [] was valid, and the machine took it: 3 to 4 with no check at all. validate() refuses it (also READ.json's, which is required_at_merge: no committed
file names one; and a key of that name), the machine does not build on it. The generator falls back on the defaults only when a file says nothing, never for null, '' or 0."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_validator_doors_25_11 as vd  # noqa: E402
from bifrost import rulesets  # noqa: E402
from bifrost.xengine import XDIR  # noqa: E402

ALL = rulesets.load_all()
SAID = "required_checks must be a list of check names, at least one"


class Empty(vd.Doors):
    def test_both_doors_refuse_an_empty_list_in_every_gate_file(self):
        for g in ALL:
            self.both_refuse(g, lambda b: b.update(required_checks=[]), SAID)

    def test_both_doors_refuse_what_is_no_list_of_names(self):
        for g in ("PT_MAP_CI", "READ", "BUILDER"):
            for v in (None, "", 0, False, {}, "Scan", True, ["a", None], [1], [["a"]]):
                self.both_refuse(g, lambda b: b.update(required_checks=v), SAID)

    def test_the_machine_says_which_file(self):
        self.assertIn("rulesets: READ: " + SAID, self.machine(READ=dict(ALL["READ"], required_checks=[])))

    def test_one_name_is_enough_and_none_said_is_none_said(self):
        self.both_take("PT_MAP_CI", lambda b: b.update(required_checks=["only this"]))
        self.both_take("READ", lambda b: b.update(required_checks=["Scan"]))
        self.both_take("PT_MAP_CI", lambda b: b.pop("required_checks"))

    def test_the_key_required_at_merge_is_not_empty_either(self):
        for v in ([], None, "Scan", [""]):
            self.assertEqual(rulesets.validate(dict(ALL["READ"], required_at_merge=v)), ["required_at_merge must be a list of check names, at least one"], v)
        self.assertEqual(rulesets.validate(dict(ALL["READ"], required_at_merge=["Scan"])), [])


class FallBack(unittest.TestCase):
    """generateConfig itself (what the file says, whether or not a machine is built on it)."""

    def cfg(self, gate, key, value):
        js = ("import {generateConfig, loadRulesets} from './generate.mjs'; const r = loadRulesets(); const [g, k, v] = JSON.parse(process.argv[1]);"
              "if (v === 'GONE') delete r[g][k]; else r[g][k] = v; const c = generateConfig(r).cfg; console.log(JSON.stringify([c.required_checks, c.required_at_merge, c.size_band, c.timers, c.from_files]))")
        out = subprocess.run(["node", "--input-type=module", "-e", js, json.dumps([gate, key, value])], cwd=XDIR, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_only_what_is_not_said_falls_back(self):
        five = ALL["PT_MAP_CI"]["required_checks"]
        names = ("required_checks", "required_at_merge", "size_band", "timers")
        for at, gate, key, default in ((0, "PT_MAP_CI", "required_checks", five), (1, "READ", "required_checks", ["Scan"]), (2, "PT_MAP_CI", "size_band", {"normal_under": 400, "split_over": 800})):
            got = self.cfg(gate, key, "GONE")
            self.assertEqual((got[at], got[4][names[at]]), (default, False), key)
            for v in (None, "", 0, False):
                got = self.cfg(gate, key, v)
                self.assertEqual((got[at], got[4][names[at]]), (v, True), (gate, key, v))
        self.assertEqual(self.cfg("PT_MAP_CI", "size_band", "GONE")[0], five)


if __name__ == "__main__":
    unittest.main()
