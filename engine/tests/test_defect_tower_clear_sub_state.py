"""Row 2411 (b): the tower half. The live consumer passes only entry_head, entered, qa_assignee, stopped, rework of payload.fields to `ledger_cmds correct`, and correct refuses a row already at the stage.
The two patches (tower-patch/dume_consumer_clear_sub_state.patch, ledger_cmds_clear_sub_state.patch) are applied with `patch -p1` to the EXCERPTS of the live files (sha c2a2b887, read 22-12 02:40) and the result is run: fields.sub_state None -> --sub-state null -> the row loses its sub_state in the same write as the stage (stage 5 and 6 only; a stage-equal row with a stale sub_state is repaired)."""
import os
import shutil
import subprocess
import tempfile
import unittest

TP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tower-patch")
EX = os.path.join(TP, "fixtures", "excerpts")


def load(name, excerpt, patch):
    d = tempfile.mkdtemp()
    shutil.copy(os.path.join(EX, excerpt), os.path.join(d, name + ".py"))
    r = subprocess.run(["patch", "-p1", "-i", os.path.join(TP, patch)], cwd=d, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    ns = {"__name__": name}
    src = open(os.path.join(d, name + ".py")).read()
    shutil.rmtree(d)

    class Refused(Exception):
        pass
    ns["Refused"] = Refused
    ns["finish"] = lambda cmd, d_, old, new, o, now: (d_, old, new)
    exec(compile(src, name, "exec"), ns)
    return ns


C = load("dume_consumer", "dume_consumer.live-c2a2b887.excerpt.py", "dume_consumer_clear_sub_state.patch")
L = load("ledger_cmds", "ledger_cmds.live-c2a2b887.excerpt.py", "ledger_cmds_clear_sub_state.patch")


def plan(stage, row, *extra):
    return L["plan"]("correct", ["7", str(stage), "--by", "dume", "--reason", "r"] + list(extra), dict(row=7, **row), 1000)


class Consumer(unittest.TestCase):
    def test_a_null_sub_state_in_fields_becomes_the_flag(self):      # AP2
        self.assertEqual(C["correct_field_args"]({"sub_state": None}), ["--sub-state", "null"])
        self.assertEqual(C["correct_field_args"]({"sub_state": None, "rework": False}), ["--rework", "false", "--sub-state", "null"])

    def test_no_key_or_a_value_adds_nothing(self):
        self.assertEqual(C["correct_field_args"]({}), [])
        self.assertEqual(C["correct_field_args"]({"sub_state": "qa"}), [])
        self.assertEqual(C["correct_field_args"](None), [])


class Correct(unittest.TestCase):
    def test_the_stage_and_the_clear_are_one_write(self):
        d, old, new = plan(5, {"stage": 4, "sub_state": "ready_to_merge"}, "--sub-state", "null")
        self.assertEqual((d["stage"], "sub_state" in d, new["sub_state"], old["sub_state"]), (5, False, None, "ready_to_merge"))

    def test_a_stage_5_row_with_a_stale_sub_state_is_repaired(self):
        d, old, new = plan(5, {"stage": 5, "sub_state": "ready_to_merge"}, "--sub-state", "null")
        self.assertNotIn("sub_state", d)

    def test_a_clean_row_at_the_stage_is_still_nothing_to_change(self):
        with self.assertRaises(L["Refused"]) as c:
            plan(5, {"stage": 5}, "--sub-state", "null")
        self.assertIn("already at stage 5, nothing to change", str(c.exception))

    def test_stage_4_and_a_value_are_refused(self):
        for st, extra in ((4, ["--sub-state", "null"]), (5, ["--sub-state", "qa"])):
            with self.assertRaises(L["Refused"]):
                plan(st, {"stage": 3, "sub_state": "qa"}, *extra)

    def test_without_the_flag_nothing_changes(self):
        d, old, new = plan(5, {"stage": 4, "sub_state": "ready_to_merge"})
        self.assertEqual(d["sub_state"], "ready_to_merge")
        with self.assertRaises(L["Refused"]):
            plan(5, {"stage": 5, "sub_state": "ready_to_merge"})


if __name__ == "__main__":
    unittest.main()
