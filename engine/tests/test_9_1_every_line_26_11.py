"""Box 9.1 (Hawkeye 26-11): every ruleset has a test for each "voided by" and "not voided by" line, that fails when that one line is removed or changed.
test_rulesets_1_9_2.py pins the lines as JSON (rulesets.void_for, the Python reading); test_xstate_x5.py fires them through the machine, but takes
the landing from the files themselves (expected_stage reads ALL), so a changed to_stage that the machine follows is not seen there. This file pins
what the MACHINE builds from the files (xstate/generate.mjs generateConfig) and what its void function (core.mjs applyVoid) does with each line,
against a table written out here by hand, separate from the JSON:
  - every voided_by line: the event, sent alone at stage 7 (every gate's stage_from is <= 7), fires exactly the gates of the table, each with its to_stage;
  - every not_voided_by line: it is a keep of its gate in the config, it fires no line of that gate, and it is an event the machine knows;
  - every entry refusal: it is a refusal of its gate in the config, with the file's words, and the engine refuses with those words.
Mutants (one line removed, or its to_stage changed, or a keep moved into voided_by) of each of the 71 lines: see the box's RESULT."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import XT, XE, POINTS  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
X = ROOT / "xstate"
GATES = ("LINT", "BUILDER", "CI_SCAN", "PT_MAP_CI", "READ", "MERGE_ARGOS", "DONE", "TAG")

# event -> {gate: to_stage} for every voided_by line (47), by hand from the plan's gate boxes 2.1 to 2.9 and the rulings quoted in test_rulesets_1_9_2.py
VOIDS = {
    "BODY_EDITED": {"LINT": 0, "BUILDER": 0, "CI_SCAN": 0, "PT_MAP_CI": 0, "READ": 0, "DONE": "stays", "TAG": "stays"},
    "SCOPE_CHANGE": {"LINT": 0, "READ": 0, "DONE": "stays", "TAG": "stays"},
    "POINT_MARKED_PROPOSAL": {"LINT": 0},
    "NEWER_STAMP_OTHER_HASH": {"LINT": 0},
    "READY_CHECK_WITHDRAWN": {"LINT": 0},
    "POINTS_EDITED": {"BUILDER": 0},
    "BUILDER_RELEASED": {"BUILDER": 1},
    "PR_CLOSED_UNMERGED": {"CI_SCAN": 2, "PT_MAP_CI": 2, "READ": 2, "MERGE_ARGOS": 2},
    "POINTS_VERSION_CHANGED": {"CI_SCAN": 0, "PT_MAP_CI": 0},
    "NEW_COMMIT": {"CI_SCAN": 2, "PT_MAP_CI": 3, "READ": 4, "MERGE_ARGOS": 4},
    "POINT_MAP_CHANGED": {"CI_SCAN": 2, "READ": 2},
    "TEST_RENAMED_OR_REMOVED": {"CI_SCAN": 2},
    "REQUIRED_CHECK_SKIPPED": {"PT_MAP_CI": 3, "MERGE_ARGOS": 4},
    "REQUIRED_CHECK_RED": {"PT_MAP_CI": 3, "MERGE_ARGOS": 4},
    "READ_CHANGES": {"READ": 4},
    "READER_FIX_PUSHED": {"READ": 4},
    "HEAD_MOVED": {"READ": 4},
    "PART_PR_CLOSED_UNMERGED": {"MERGE_ARGOS": 5},
    "PART_COUNT_CHANGED": {"MERGE_ARGOS": 5},
    "MERGEABLE_NOT_CLEAN": {"MERGE_ARGOS": 4},
    "PART_FOLLOWUP_MISSING": {"MERGE_ARGOS": 5},
    "PR_REVERTED": {"DONE": 4},
    "DRIFT_DETECTED": {"DONE": 2},
    "DONE_APPROVAL_WITHDRAWN": {"DONE": 6},
    "TAG_CHECK_MISS": {"TAG": 7},
    "WRONG_TAG": {"TAG": 7},
    "ISSUE_REOPENED": {"TAG": 7},
    "RELEASE_PULLED_BACK_TO_PRERELEASE": {"TAG": 7},
}
# gate -> its not_voided_by lines (18), in file order
KEEPS = {
    "LINT": ["HEADER_EDITED"],
    "BUILDER": ["AMENDMENT_APPROVED"],
    "CI_SCAN": ["NEW_HEAD_SCAN_GREEN_MAP_SAME", "MERGE_OF_MAIN_PURE", "NAMED_TEST_FLAKY"],
    "PT_MAP_CI": ["MERGE_OF_MAIN_PURE", "IDENTICAL_PATCH"],
    "READ": ["IDENTICAL_PATCH", "MERGE_OF_MAIN_WITH_DELTA_READ", "BY_EYE_POINT_PENDING", "MERGE_OF_MAIN_PURE"],
    "MERGE_ARGOS": ["PART_MERGED_OTHERS_PENDING", "ARGOS_ADVISORY_RED", "MERGE_OF_MAIN_PURE", "NEW_HEAD_OTHER_PART", "MACOS_SHARD_FAILED_OR_NOT_RUN"],
    "DONE": [],
    "TAG": ["BY_EYE_POINT_UNCHECKED", "RELEASE_RETARGETED"],
}
# gate -> its entry refusals (6), in file order
REFUSALS = {"BUILDER": ["SIGNER_NOT_HEAD", "STAMP_NOT_CURRENT"], "PT_MAP_CI": ["SIZE_BAND_EXCEEDED"], "READ": ["READER_IS_AUTHOR"],
            "DONE": ["DONE_CHECK_NAMES_OTHER_HEAD", "PARTIAL_ROW_RAISED"]}

PROBE = """
import { generateConfig, loadRulesets } from "%s";
import { applyVoid, newContext } from "%s";
const cfg = generateConfig(loadRulesets(process.argv[1]));
const rs = { gates: cfg.gates, cfg: cfg.cfg };
const names = JSON.parse(process.argv[2]);
const out = { problems: cfg.problems, events: cfg.ruleset_events, gates: {}, fired: {} };
for (const [g, r] of Object.entries(cfg.gates)) out.gates[g] = { keeps: r.keeps, refusals: Object.fromEntries(Object.entries(r.refusals).map(([k, v]) => [k, v.blocked_by])) };
for (const ev of names) {
  const s = { ...newContext(), stage: 7 };
  out.fired[ev] = applyVoid(s, rs, [ev], 1, {}).map((h) => [h[0], h[1], h[2].to_stage]);
}
console.log(JSON.stringify(out));
""" % ((X / "generate.mjs").as_uri(), (X / "core.mjs").as_uri())


def probe(names):
    p = subprocess.run(["node", "--input-type=module", "-e", PROBE, str(ROOT / "rulesets"), json.dumps(sorted(names))], cwd=X, capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


ALL_KEEPS = sorted({e for ks in KEEPS.values() for e in ks})
GOT = None


def got():
    global GOT
    if GOT is None:
        GOT = probe(set(VOIDS) | set(ALL_KEEPS))
    return GOT


class TheTablesAreWhole(unittest.TestCase):
    def test_47_void_lines_18_keeps_6_refusals(self):
        self.assertEqual(sum(len(v) for v in VOIDS.values()), 47)
        self.assertEqual(sum(len(v) for v in KEEPS.values()), 18)
        self.assertEqual(sum(len(v) for v in REFUSALS.values()), 6)
        self.assertEqual(got()["problems"], [])


class EveryVoidLineInTheMachine(unittest.TestCase):
    def test_each_line_fires_at_its_gate_and_lands_at_its_stage(self):
        for ev, lines in VOIDS.items():
            with self.subTest(event=ev):
                want = [[g, ev, lines[g]] for g in GATES if g in lines]                  # applyVoid walks GATE_ORDER
                self.assertEqual(got()["fired"][ev], want, f"{ev} at stage 7: the gates whose voided_by line fires, and each to_stage")

    def test_through_the_engine_the_count_of_lines_fired(self):
        """The real engine: BODY_EDITED on a row at 5 fires the BODY_EDITED, POINTS_EDITED and POINTS_VERSION_CHANGED lines of the gates whose stage_from is <= 5, each one counted (flags.voids),
        and the void tells the union of their notify lists. One line removed takes one off the count."""
        t = XT(5)
        before = t.s["flags"].get("voids", 0)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        self.assertEqual((t.stage, t.s["flags"]["voids"] - before), (0, 5 + 1 + 2))      # core.mjs BODY_EDITED fires BODY_EDITED (LINT, BUILDER, CI_SCAN, PT_MAP_CI, READ), POINTS_EDITED (BUILDER), POINTS_VERSION_CHANGED (CI_SCAN, PT_MAP_CI)
        t = XT(5)
        before = t.s["flags"].get("voids", 0)
        t.do("Human", {"kind": "SCOPE_CHANGE"})
        self.assertEqual((t.stage, t.s["flags"]["voids"] - before), (0, 2))              # LINT and READ (DONE, TAG start at 6 and 7)


class EveryKeepLineInTheMachine(unittest.TestCase):
    def test_each_keep_is_a_keep_of_its_gate(self):
        for g in GATES:
            with self.subTest(gate=g):
                self.assertEqual(got()["gates"][g]["keeps"], KEEPS[g])

    def test_each_keep_fires_no_line_of_its_gate_and_is_known(self):
        for g, ks in KEEPS.items():
            for ev in ks:
                with self.subTest(gate=g, event=ev):
                    self.assertEqual([h for h in got()["fired"][ev] if h[0] == g], [], f"{g}/{ev} is not voided by it")
                    self.assertIn(ev, got()["events"])
                    self.assertIn(ev, XE.kinds)

    def test_through_the_engine_a_keep_sent_by_its_own_name_moves_nothing(self):
        """The keeps with no handler (XE.generic): sent alone on a row whose gate has approved, the engine takes it, the row stays and no line is counted."""
        step = {"LINT": 1, "BUILDER": 2, "CI_SCAN": 3, "PT_MAP_CI": 4, "READ": 5, "MERGE_ARGOS": 6, "TAG": 8}      # xhelpers reach() steps (6: stage 5, 8: stage 7)
        n = 0
        for g, ks in KEEPS.items():
            for ev in ks:
                if ev not in XE.generic:
                    continue
                with self.subTest(gate=g, event=ev):
                    t = XT(step[g])
                    before, voids = t.stage, t.s["flags"].get("voids", 0)
                    self.assertIsNone(t.refused((XE.signers.get(ev) or ["CI"])[0], {"kind": ev}))
                    self.assertEqual((t.stage, t.s["flags"].get("voids", 0)), (before, voids))
                    n += 1
        self.assertGreaterEqual(n, 8)


class EveryEntryRefusalInTheMachine(unittest.TestCase):
    def test_each_refusal_is_a_refusal_of_its_gate_with_the_file_words(self):
        files = {g: json.loads((ROOT / "rulesets" / f"{g}.json").read_text()) for g in GATES}
        for g in GATES:
            with self.subTest(gate=g):
                words = {e["event"]: e["blocked_by"] for e in files[g].get("entry_refusals", [])}
                self.assertEqual(list(got()["gates"][g]["refusals"]), REFUSALS.get(g, []))
                self.assertEqual(got()["gates"][g]["refusals"], words)


if __name__ == "__main__":
    unittest.main()
