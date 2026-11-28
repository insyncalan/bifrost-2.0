"""P2-01 box: the reused files exist, decide.mjs exists, and the old files the plan keeps until P2-18 are still there."""
import os
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REUSED = [
    "xstate/machine.mjs", "xstate/generate.mjs", "xstate/routes.mjs",
    "xstate/diagram.mjs", "bifrost/xengine.py", "bifrost/common.py",
    "bifrost/cli.py",
]
ADDED = ["xstate/decide.mjs"]
GATE_RULESETS = ["BUILDER", "CI_SCAN", "DONE", "LINT", "MERGE_ARGOS",
                 "PT_MAP_CI", "READ", "TAG"]
KEPT_UNTIL_P2_18 = ["xstate/worker.mjs", "xstate/core.mjs"] + [
    "rulesets/%s.json" % n for n in GATE_RULESETS]
KEPT_TESTS = ["tests/test_parts_agree_25_11.py", "tests/test_parts_named_25_11.py",
              "tests/test_lang_open_parts_26_11.py", "tests/test_rulesets_1_9_2.py"]


class P201ReusedFiles(unittest.TestCase):
    def test_reused_files_exist(self):
        missing = [p for p in REUSED if not os.path.isfile(os.path.join(ENGINE, p))]
        self.assertEqual(missing, [])

    def test_the_added_decide_file_exists(self):
        missing = [p for p in ADDED if not os.path.isfile(os.path.join(ENGINE, p))]
        self.assertEqual(missing, [])

    def test_old_files_are_kept_until_the_drop_row_p2_18(self):
        """The plan keeps them while they have users; dropping them is row P2-18, so none may vanish before it."""
        gone = [p for p in KEPT_UNTIL_P2_18 if not os.path.isfile(os.path.join(ENGINE, p))]
        self.assertEqual(gone, [])

    def test_gate_and_parts_tests_kept_until_p2_18(self):
        """The gate-ruleset test and the parts tests stay with the old files until row P2-18 drops them."""
        gone = [p for p in KEPT_TESTS if not os.path.isfile(os.path.join(ENGINE, p))]
        self.assertEqual(gone, [])


if __name__ == "__main__":
    unittest.main()
