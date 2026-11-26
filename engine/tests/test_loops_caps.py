"""Plan item 3 (Wanda's order 24-11): the `loop` block in every gate file: do / verify / count / cap / escalate (Anthropic loop rules). This file pins the RULE DATA and its
validation; the machine that enforces it is item 4 (tests/test_loops_machine.py). Caps are the Human's ('caps ok' 24-11 ~15:45, Wanda section 3): a test here pins each value."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bifrost import rulesets  # noqa: E402

ALL = rulesets.load_all()
# gate: (stage, counts, same, cap, escalate_to): section 3 of the 24-11 19:44 copy (newest ruling wins, Wanda 25-11 00:35), in the ids of the renumber
TABLE = {
    "LINT": (0, ["REVIEW_CHANGES"], None, 2, "wanda"),
    "BUILDER": (1, ["BALANCE_COUNT"], None, None, None),
    "CI_SCAN": (2, ["CHASE"], None, 2, "Head"),
    "PT_MAP_CI": (3, ["CHECK_RED"], "cause", 3, "Head"),
    "READ": (4, ["READ_CHANGES"], None, 2, "wanda"),
    "MERGE_ARGOS": (5, ["MERGE_REFUSED", "NEW_COMMIT"], None, 2, "Head"),      # ruling 6, 25-11 (M18865)
    "DONE": (6, ["SHARD_FAILED"], None, 1, "Head"),
    "TAG": (7, [], None, None, None),
}


class TheRuleData(unittest.TestCase):
    def test_every_gate_file_carries_a_loop_block_with_the_ruled_cap(self):
        self.assertEqual(set(ALL), set(TABLE))
        for g, (stage, counts, same, cap, to) in TABLE.items():
            lp = ALL[g]["loop"]
            self.assertEqual((lp["stage"], lp["counts"], lp["same"], lp["cap"], lp["escalate_to"]), (stage, counts, same, cap, to), g)
            self.assertEqual(lp["stage"], ALL[g]["stage_from"], f"{g}: the loop of a stage lives in the gate that leaves it")

    def test_every_file_with_its_loop_validates(self):
        for g, rs in ALL.items():
            self.assertEqual(rulesets.validate(rs), [], g)

    def test_the_stages_with_no_cap_say_so_on_purpose(self):
        for g in ("BUILDER", "TAG"):
            self.assertIn("cap", ALL[g]["loop"])
            self.assertIsNone(ALL[g]["loop"]["cap"])
            self.assertIsNone(ALL[g]["loop"]["escalate_to"])

    def test_the_schema_file_knows_the_block(self):
        schema = json.loads((ROOT / "rulesets" / "schema.json").read_text())
        self.assertIn("loop", schema["properties"])
        self.assertEqual(set(schema["properties"]["loop"]["required"]), {"stage", "counts", "same", "cap", "action", "source"})


class Validation(unittest.TestCase):
    def bad(self, change, word):
        rs = copy.deepcopy(ALL["PT_MAP_CI"])
        change(rs["loop"])
        probs = rulesets.validate(rs)
        self.assertTrue(any(word in p for p in probs), (word, probs))

    def test_the_block_must_name_its_stage_and_it_must_be_the_gates(self):
        self.bad(lambda lp: lp.update(stage=4), "loop.stage")

    def test_a_cap_is_written_on_purpose_and_is_a_whole_number_or_null(self):
        self.bad(lambda lp: lp.pop("cap"), "loop.cap is required")
        self.bad(lambda lp: lp.update(cap=0), "loop.cap must be")
        self.bad(lambda lp: lp.update(cap=-1), "loop.cap must be")
        self.bad(lambda lp: lp.update(cap=True), "loop.cap must be")
        self.bad(lambda lp: lp.update(cap="3"), "loop.cap must be")

    def test_a_cap_needs_a_role_to_escalate_to_never_a_name(self):
        self.bad(lambda lp: lp.update(escalate_to="Wanda"), "loop.escalate_to")
        self.bad(lambda lp: lp.update(escalate_to=None), "loop.escalate_to")
        self.bad(lambda lp: lp.update(resolved_by=["Wanda"]), "loop.resolved_by")
        self.bad(lambda lp: lp.update(resolved_by=[]), "loop.resolved_by")

    def test_a_loop_with_cap_null_has_no_escalation_target(self):
        rs = copy.deepcopy(ALL["BUILDER"])
        rs["loop"]["escalate_to"] = "Head"
        self.assertTrue(any("cap null" in p for p in rulesets.validate(rs)))

    def test_counts_action_and_source_are_required(self):
        self.bad(lambda lp: lp.update(counts="CHECK_RED"), "loop.counts")
        self.bad(lambda lp: lp.update(counts=[]), "loop.counts")
        self.bad(lambda lp: lp.pop("action"), "loop.action")
        self.bad(lambda lp: lp.pop("source"), "loop.source")
        self.bad(lambda lp: lp.pop("same"), "loop.same")

    def test_a_file_with_no_loop_block_still_validates_for_now(self):
        rs = copy.deepcopy(ALL["LINT"])
        rs.pop("loop")
        self.assertEqual(rulesets.validate(rs), [])


if __name__ == "__main__":
    unittest.main()
