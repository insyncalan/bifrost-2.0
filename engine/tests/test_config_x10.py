"""X.10: required_checks, size_band and the timers come from the gate files, for the machine AND the scheduler; a change in a file changes behaviour."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets, scheduler  # noqa: E402
from bifrost.xengine import XEngine  # noqa: E402
from xhelpers import XE, XT  # noqa: E402


class FromTheFiles(unittest.TestCase):
    def copy(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        for f in rulesets.RULESETS.glob("*.json"):
            shutil.copy(f, tmp / f.name)
        return tmp

    def test_the_machine_reads_all_three_from_the_files(self):
        c = XE.config
        pt, bd = rulesets.load_all()["PT_MAP_CI"], rulesets.load_all()["BUILDER"]
        self.assertEqual(c["required_checks"], pt["required_checks"])
        self.assertEqual(c["size_band"], pt["size_band"])
        self.assertEqual(c["timers"], bd["timers"])
        self.assertEqual(c["from_files"], {"required_checks": True, "required_at_merge": False, "size_band": True, "timers": True})

    def test_the_scheduler_timers_are_the_files(self):
        self.assertEqual(scheduler.file_timers(), {**scheduler.CONFIG["timers"], **rulesets.load_all()["BUILDER"]["timers"]})

    def test_a_timer_changed_in_a_file_changes_when_the_scheduler_acts(self):
        # Wanda 24-11 18:40: the old version only compared lengths and passed even if the file had no effect on due(). Now each timer is
        # changed in a copy of the file and the SAME ticket at the SAME instant is owed a different thing.
        tmp = self.copy()
        t = XT(4)                                                  # stage 4 still runs the STUCK_CHECK clock from `timers` (stage 3 and Merged have their own `stage_hours` since 24-11)
        state = t.s
        later = state["stage_since"] + 2 * 3600                    # 2 h in the stage: under the file's 4 h, over 1 h
        kinds = lambda envs: sorted(e["event"]["kind"] for e in envs)
        real = scheduler.file_timers()
        self.assertGreater(real["check_every_h"], 2)               # the premise: the real file does not ask for a check at 2 h
        before = scheduler.due("T1", state, later)
        self.assertNotIn("STUCK_CHECK", kinds(before))
        b = json.loads((tmp / "BUILDER.json").read_text())
        b["timers"]["check_every_h"] = 1
        (tmp / "BUILDER.json").write_text(json.dumps(b))
        faster = scheduler.due("T1", state, later, timers=scheduler.file_timers(tmp))
        self.assertEqual(scheduler.file_timers(tmp)["check_every_h"], 1)
        self.assertIn("STUCK_CHECK", kinds(faster))                # the file change made the scheduler act
        self.assertNotEqual(kinds(faster), kinds(before))
        b["timers"]["check_every_h"] = 99                          # and the other way: a slower file stops an action the real file takes
        (tmp / "BUILDER.json").write_text(json.dumps(b))
        late = state["stage_since"] + 5 * 3600
        self.assertIn("STUCK_CHECK", kinds(scheduler.due("T1", state, late)))
        self.assertNotIn("STUCK_CHECK", kinds(scheduler.due("T1", state, late, timers=scheduler.file_timers(tmp))))

    def test_the_stage_2_clock_follows_the_file_too(self):
        tmp = self.copy()
        t = XT(2)                                                  # a builder is assigned: Building has its ruled hours 2 / 5 / 6 (stage_hours)
        state = t.s
        later = state["stage_since"] + int(1.5 * 3600)             # 1.5 h: under the real file's first step (2 h), over 1 h
        kinds = lambda envs: [e["event"]["kind"] for e in envs]
        a = kinds(scheduler.due("T1", state, later))
        self.assertNotIn("DEEP_DIVE", a)
        b = json.loads((tmp / "BUILDER.json").read_text())
        b["stage_hours"]["2"] = [1, 2, 3]
        (tmp / "BUILDER.json").write_text(json.dumps(b))
        fast = kinds(scheduler.due("T1", state, later, hours=scheduler.file_stage_hours(tmp)))
        self.assertIn("DEEP_DIVE", fast)                           # the file change alters what is owed at the same instant
        self.assertNotEqual(a, fast)

    def test_the_ruled_stage_hours_are_the_files_and_a_changed_file_changes_when_the_scheduler_acts(self):
        # plan item 7: BUILDER.json stage_hours: 3 PR open Hour 0 / +2 / +4, 2 Building 2 / 5 / 6, 6 Merged 4 / 8 / 12 (ALAN 25-11 12:47, R10a: his D4)
        self.assertEqual(scheduler.file_stage_hours(), {2: [2, 5, 6], 3: [0, 2, 4], 6: [4, 8, 12]})
        tmp = self.copy()
        t = XT(3)
        state = t.s
        at = state["stage_since"] + 3 * 3600                       # 3 h in PR open: the second step (+2) is due, the third (+4) is not
        kinds = lambda envs: [(e["event"]["kind"], e["event"].get("level")) for e in envs]
        self.assertEqual(kinds(scheduler.due("T1", state, at)), [("STUCK_ALERT", "alert")])
        b = json.loads((tmp / "BUILDER.json").read_text())
        b["stage_hours"]["3"] = [0, 1, 3]                           # the file now says +1 and +3
        (tmp / "BUILDER.json").write_text(json.dumps(b))
        self.assertEqual(kinds(scheduler.due("T1", state, at, hours=scheduler.file_stage_hours(tmp))), [("STUCK_ALERT", "super")])
        b["stage_hours"]["3"] = [0, 5, 9]
        (tmp / "BUILDER.json").write_text(json.dumps(b))
        self.assertEqual(kinds(scheduler.due("T1", state, at, hours=scheduler.file_stage_hours(tmp))), [("STUCK_CHECK", None)])      # only the Hour 0 step is due

    def test_a_bad_stage_hours_block_is_refused_by_the_validator(self):
        from bifrost import rulesets
        rs = dict(rulesets.load_all()["BUILDER"])
        for bad in ({"3": [0, 2]}, {"3": [4, 2, 0]}, {"9": [0, 1, 2]}, {"3": [0, 2, "x"]}, {"three": [0, 1, 2]}):
            rs2 = dict(rs); rs2["stage_hours"] = bad
            self.assertTrue(any("stage_hours" in p for p in rulesets.validate(rs2)), bad)

    def test_a_required_check_changed_in_a_file_changes_stage_4(self):
        tmp = self.copy()
        p = json.loads((tmp / "PT_MAP_CI.json").read_text())
        p["required_checks"] = p["required_checks"][:1]            # only 'Tests passed'
        (tmp / "PT_MAP_CI.json").write_text(json.dumps(p))
        x = XEngine(rulesets_dir=tmp)
        self.addCleanup(x.close)
        t = XT(3, engine=x)
        head = t.s["pr"]["head"]
        t.do("CI", {"kind": "CHECK_GREEN", "name": p["required_checks"][0], "head": head})
        self.assertEqual(t.stage, 4)                               # one check is enough now; with the real files it needs five
        t2 = XT(3)
        t2.do("CI", {"kind": "CHECK_GREEN", "name": p["required_checks"][0], "head": t2.s["pr"]["head"]})
        self.assertEqual(t2.stage, 3)

    def test_a_size_band_changed_in_a_file_moves_the_size_rule(self):
        tmp = self.copy()
        p = json.loads((tmp / "PT_MAP_CI.json").read_text())
        p["size_band"] = {"normal_under": 50, "split_over": 60}
        (tmp / "PT_MAP_CI.json").write_text(json.dumps(p))
        x = XEngine(rulesets_dir=tmp)
        self.addCleanup(x.close)
        small = XT(3, engine=x, size=100)                          # over the new split line: the gate does not pass
        full = XT(3, size=100)
        for t in (small, full):
            t.green(t.s["pr"]["head"])
        self.assertLess(small.stage, full.stage)


if __name__ == "__main__":
    unittest.main()
