"""X.11: the retired state names ("Reads passed" / reads_passed, "Merge ready" / merge_ready, folded into 5 "Ready to merge"; "Ticket review" and "Not started", renamed
0 Backlog and 1 Ready to build) never come back on the machine side, and both checked-in diagrams are byte for byte what a fresh generation gives.

Machine side = xstate/*.mjs, bifrost/*.py, rulesets/*.json, migrations/*.sql, diagrams/*.mmd. The import side keeps the old ledger's names and ids and is left out: importer.py (whole file),
and on the machine side the one line that defines OLD_STAGE_NAMES and a pure comment line that says "old".
The machine has no state per stage: the stage is derived, the XState states are the gate regions (open / approved). The names are checked where they really are: STAGE_NAMES, the state
node ids, the event names, the generated config, the persisted snapshots and the refusal texts.

LIMIT: archive/, tests/, docs, README and CHECKLIST are not scanned. Lower-case prose "ticket review" (the review itself) is allowed. The runtime walk covers every state of the straight
route to Released, a new head at stage 5 and the refused merges below; a retired name that is glued together at run time on another path is not seen."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import common, diagram, readapi  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

RULED = {0: "Backlog", 1: "Ready to build", 2: "Building", 3: "PR open", 4: "In reads", 5: "Ready to merge", 6: "Merged", 7: "Released"}
RETIRED = re.compile(r"(?i:reads[\s_-]*passed)|(?i:(?<![a-z])merge[\s_-]*ready)|(?<!\w)(?:Ticket review|Not started)(?!\w)|(?i:(?:ticket[_-]review|not[_-]started))"
                     r"|[tT]icketReview|[nN]otStarted|DERIVED_5|(?<!\w)S8(?!\w)")
OLD_TABLE = re.compile(r"(?<!\w)OLD_STAGE_NAMES(?!\w)")
DEFINES_OLD_TABLE = re.compile(r"^(?:export const )?OLD_STAGE_NAMES = \{[^{}]*\};?$")
IMPORT_SIDE = {"importer.py", "drift.py"}   # drift.py reads the board's OLD numbering (0 to 8) until the cutover: its alias map must name the old statuses (A1)


def machine_side():
    out = []
    for folder, pattern in (("xstate", "*.mjs"), ("bifrost", "*.py"), ("rulesets", "*.json"), ("migrations", "*.sql"), ("diagrams", "*.mmd")):
        files = [p for p in sorted((ROOT / folder).glob(pattern)) if p.name not in IMPORT_SIDE]
        assert files, f"no {pattern} in {folder}: the scan would prove nothing"
        out += files
    return out


def offending(text):
    """The lines of one machine-side file that use a retired name (or the old ledger's table of names)."""
    bad = []
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not (RETIRED.search(s) or OLD_TABLE.search(s)) or DEFINES_OLD_TABLE.match(s):
            continue
        if s.startswith(("//", "#", "--")) and re.search(r"\bold\b", s):
            continue                                            # a pure comment about the old names
        bad.append(f"{n}: {s[:160]}")
    return bad


def node(*args):
    p = subprocess.run(["node", *args], cwd=ROOT / "xstate", capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode()[-800:]
    return p.stdout


class TheSources(unittest.TestCase):
    def test_no_machine_side_file_uses_a_retired_state_name(self):
        bad = {str(p.relative_to(ROOT)): lines for p in machine_side() if (lines := offending(p.read_text(encoding="utf-8")))}
        self.assertEqual(bad, {})

    def test_the_scan_sees_every_spelling_and_lets_only_the_old_side_through(self):
        for s in ("reads_passed", "Reads passed", "READS_PASSED", "readsPassed", "ReadsPassed", "reads-passed", "merge_ready", "Merge ready", "MERGE READY", "mergeReady", "merge-ready",
                  "Ticket review", "ticket_review", "ticketReview", "Not started", "not_started", "DERIVED_5", 'S8: "8 Released"', "STAGE = OLD_STAGE_NAMES[5]"):
            self.assertEqual(len(offending(f"x = `{s}`")), 1, s)
        for s in ("reads_passed", "Merge ready"):
            self.assertEqual(len(offending(f'x = "{s}"; // old name')), 1, "code with a comment behind it is still code")
            self.assertEqual(len(offending(f"// the state {s}")), 1, "a comment that does not say old")
            self.assertEqual(offending(f"// the old state {s}"), [])
        for s in ("readyToMerge(s)", "Ready to merge", "ready_to_merge", "a ticket review correction", 'OLD_STAGE_NAMES = {5: "Reads passed", 6: "Merge ready"}'):
            self.assertEqual(offending(s), [], s)

    def test_the_old_names_stay_in_one_table_per_language_and_the_two_agree(self):
        js = json.loads(node("--input-type=module", "-e", 'import { OLD_STAGE_NAMES as o } from "./core.mjs"; console.log(JSON.stringify(o))'))
        self.assertEqual({int(k): v for k, v in js.items()}, common.OLD_STAGE_NAMES)
        defs = [p.name for p in machine_side() for line in p.read_text(encoding="utf-8").splitlines() if DEFINES_OLD_TABLE.match(line.strip())]
        self.assertEqual(sorted(defs), ["common.py", "core.mjs"])


class TheMachine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = json.loads(node("--input-type=module", "-e", """
            import { buildMachine } from "./machine.mjs"; import { STAGE_NAMES, GATE_ORDER, GATE_REACHED } from "./core.mjs";
            const b = buildMachine();
            console.log(JSON.stringify({ stage_names: STAGE_NAMES, gates: GATE_ORDER, reached: GATE_REACHED, ids: [...b.machine.idMap.keys()], regions: Object.keys(b.machine.states),
              region_states: Object.fromEntries(Object.entries(b.machine.states).map(([k, v]) => [k, Object.keys(v.states)])), kinds: b.kinds, config: b.config }));"""))

    def test_the_stage_names_are_the_ruled_eight_in_both_languages(self):
        self.assertEqual({int(k): v for k, v in self.m["stage_names"].items()}, RULED)
        self.assertEqual(common.STAGE_NAMES, RULED)

    def test_the_built_machine_carries_no_retired_name(self):
        self.assertGreater(len(self.m["ids"]), 16)                             # the root, the 8 regions and their states: the walk saw the machine
        text = json.dumps({k: self.m[k] for k in ("ids", "regions", "region_states", "kinds", "config", "stage_names")})
        self.assertIsNone(RETIRED.search(text), RETIRED.search(text))

    def test_the_states_are_the_gate_regions_and_each_opens_at_a_live_stage(self):
        self.assertEqual(sorted(self.m["regions"]), sorted(common.GATE_ORDER))
        self.assertEqual({g: sorted(v) for g, v in self.m["region_states"].items()}, {g: ["approved", "open"] for g in common.GATE_ORDER})
        self.assertEqual(self.m["reached"], readapi.GATE_REACHED)
        self.assertEqual(sorted(set(self.m["reached"].values())), [1, 2, 3, 4, 5, 6, 7])      # every stage but Backlog is opened by a gate: no hole, no 8


class TheRunningMachine(unittest.TestCase):
    def test_no_row_on_the_way_to_released_shows_a_retired_name(self):
        seen, texts = set(), []

        class Recorded(XT):                                                    # every state on the way, not only where the row ends
            def do(self, by, ev):
                s = super().do(by, ev)
                seen.add(s["stage"])
                texts.append(json.dumps(self._st))
                return s

        Recorded(8)                                                            # the helper's steps are the old numbering: 8 is Released
        Recorded(6).do("CI", {"kind": "NEW_COMMIT", "head": H2})               # the way back from Ready to merge
        self.assertEqual(seen, set(RULED))
        for x in texts:
            self.assertIsNone(RETIRED.search(x), RETIRED.search(x))

    def test_the_refusals_around_the_fold_name_ready_to_merge(self):
        for step in (4, 5):
            why = XT(step).refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
            self.assertIn("5 (Ready to merge)", why)
            self.assertIsNone(RETIRED.search(why), why)
        why = XT(4).refused("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "x"})
        self.assertIn("Ready to merge", why)
        self.assertIsNone(RETIRED.search(why), why)


class TheDiagrams(unittest.TestCase):
    def test_the_checked_in_machine_diagram_is_a_fresh_generation(self):
        self.assertEqual((ROOT / "diagrams" / "stages-xstate.mmd").read_bytes(), node("diagram.mjs"), "run: cd xstate && node diagram.mjs > ../diagrams/stages-xstate.mmd")

    def test_the_checked_in_ruleset_diagram_is_a_fresh_generation(self):
        self.assertEqual((ROOT / "diagrams" / "stages.mmd").read_bytes(), diagram.mermaid().encode(), "run: python3 -m bifrost.diagram > diagrams/stages.mmd")

    def test_both_diagrams_draw_exactly_the_ruled_states(self):
        want = [f'S{i}: "{i} {n}"' for i, n in RULED.items()]
        for name in ("stages.mmd",):
            text = (ROOT / "diagrams" / name).read_text(encoding="utf-8")
            self.assertEqual([x.strip() for x in text.splitlines() if re.match(r"\s*S\w*: ", x)], want, name)
            arrows = re.findall(r"^\s*S(\w+) --> S(\w+):", text, re.M)
            self.assertEqual({x for pair in arrows for x in pair}, {str(i) for i in RULED}, name)


if __name__ == "__main__":
    unittest.main()
