"""P3-01 box: "Reused: scheduler.py, rulesets.py (changes); WIP m-b314 escalation events (untested)."
Pins what is on main for that row: the two reused files and what they hold (the escalation and sweep event names they know), the new files that take over the
sweep (bifrost/sweep.py, rules/sweep.json) and the escalation names of the code and of the rule files.
LIMIT: the WIP branch m-b314 is not on main and not in this repository; nothing here reads it. 'changes' (scheduler.py and rulesets.py to be changed for the sweep rules) is not
pinned as a diff: the test pins that both files are still there with the names below, and that sweep.py is the file that reads rules/sweep.json."""
import ast
import inspect
import json
import re
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
ROOT = ENGINE.parent
sys.path.insert(0, str(ENGINE))

from bifrost import readapi, rulesets, scheduler  # noqa: E402

SCHEDULER_LINE_KINDS = [
    "UNASSIGNED_ALERT", "STUCK_ALERT", "STALLED", "CHASE", "STUCK_CHECK", "BALANCE_COUNT", "READY_ESCALATED", "DEEP_DIVE", "BUILDER_RELEASED", "STAGE_RETURN",
    "BUILD_NOT_CHECKED", "BUILD_KEPT", "EVIDENCE_READ", "BUILD_STAYS", "SWEEP_PAUSED", "PIN_EXPIRED", "HOLD_OLD", "CUT_ALERT"]
ESCALATION_NAMES_IN_RULESETS = ["LOOP_RESOLVED", "READY_ESCALATED", "STUCK_ALERT", "UNASSIGNED_ALERT", "SWEEP_PAUSED", "SWEEP_RESUMED", "STALLED", "CHASE"]


def rows_of(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class P301ReusedFiles(unittest.TestCase):
    def test_the_two_reused_files_are_there_and_the_sweep_files_that_take_over_beside_them(self):
        for p in ("bifrost/scheduler.py", "bifrost/rulesets.py", "bifrost/sweep.py", "rules/sweep.json"):
            self.assertTrue((ENGINE / p).is_file(), p)
        self.assertEqual(sorted(p.name for p in (ENGINE / "rules").glob("*.json")), ["known_reasons.json", "qa.json", "sweep.json"])
        self.assertTrue((ROOT / "rules" / "transitions.json").is_file())

    def test_sweep_py_reads_the_one_rules_file_and_does_not_import_the_old_scheduler(self):
        src = (ENGINE / "bifrost" / "sweep.py").read_text(encoding="utf-8")
        self.assertIn('RULES = Path(__file__).resolve().parent.parent / "rules" / "sweep.json"', src)
        names = set()
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.Import):
                names |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                names.add(n.module or "")
                names |= {a.name for a in n.names}
        parts = {part for name in names for part in name.split(".")}
        self.assertNotIn("scheduler", parts)
        self.assertNotIn("rulesets", parts)

    def test_scheduler_line_knows_every_scheduler_event_kind_by_name(self):
        """line() falls back to 'scheduler event <kind>' for a kind it does not know, so each name below must have its own sentence."""
        keys = [k.value for n in ast.walk(ast.parse(inspect.getsource(scheduler.line))) if isinstance(n, ast.Dict) for k in n.keys if isinstance(k, ast.Constant)]
        self.assertEqual(keys, SCHEDULER_LINE_KINDS)
        for k in SCHEDULER_LINE_KINDS:
            self.assertNotIn("scheduler event", scheduler.line({"kind": k, "hours": 5, "stage": 3, "rows": [], "window_h": 1}, "T1"), k)
        self.assertEqual(scheduler.line({"kind": "NOT_A_KIND"}, "T1"), "ticket T1: scheduler event NOT_A_KIND")

    def test_the_scheduler_escalation_line_names_the_head_and_holds_nothing(self):
        self.assertEqual(scheduler.line({"kind": "READY_ESCALATED", "hours": 4}, "T1"),
                         "ticket T1: 4 h in Ready to build with no builder and no activity: ESCALATE to wanda (nothing holds the row)")
        self.assertIn("SUPER ALERT to the Head", scheduler.line({"kind": "STUCK_ALERT", "hours": 13, "stage": 4, "level": "super"}, "T1"))
        self.assertEqual(scheduler.QUEUE_LIMIT, 10)

    def test_rulesets_still_knows_the_escalation_and_sweep_event_names_and_who_may_resume(self):
        for n in ESCALATION_NAMES_IN_RULESETS:
            self.assertIn(n, rulesets.HANDLED_EVENTS, n)
        self.assertEqual(rulesets.SWEEP_RESUMERS, ("Head", "Human"))
        self.assertEqual(rulesets.LOOP_RESOLVERS, ("FDE", "Product Manager", "Head", "Human", "wanda"))
        self.assertIn("escalate_to", rulesets.KEYS["loop"])
        self.assertEqual(rulesets.GATES, ("LINT", "BUILDER", "CI_SCAN", "PT_MAP_CI", "READ", "MERGE_ARGOS", "DONE", "TAG"))

    def test_the_old_events_for_opening_and_resolving_an_escalation_are_these_names_only(self):
        """The reuse map calls the WIP 'escalation open/resolve events'. On main the open side is the flag set inside another event's fold (kinds below) and the resolve event is LOOP_RESOLVED."""
        kinds = re.findall(r'kind="(\w+)"', inspect.getsource(readapi.escalations))
        self.assertEqual(kinds, ["loop", "back_to_4_from_5", "ready"])
        for bad in ("ESCALATION_OPENED", "ESCALATION_RESOLVED", "ESCALATION_OPEN", "ESCALATION_RESOLVE"):
            self.assertNotIn(bad, rulesets.HANDLED_EVENTS)
        self.assertIn("LOOP_RESOLVED", rulesets.HANDLED_EVENTS)

    def test_the_transition_rows_that_escalate_are_two_named_rows(self):
        got = [(r["id"], r["event"], r["from"], r["effect"]["to"]) for r in rows_of("rules/transitions.json")["rows"] if (r.get("effect") or {}).get("work") == "escalated"]
        self.assertEqual(got, [("T09", "BUILD_ROUND_LIMIT_HIT", ["2"], ["Jarvis", "Wanda"]),
                               ("T14", "BODY_CHANGED_IN_FLIGHT", ["2", "3", "4", "4R"], ["Jarvis", "Wanda"])])

    def test_the_sweep_rules_escalate_to_these_roles_per_stage_and_tell_only_jarvis_live(self):
        sw = rows_of("engine/rules/sweep.json")
        self.assertEqual(sw["live"], ["Jarvis"])
        per_stage = {}
        for r in sw["rungs"]:
            for side in ("pass", "fail"):
                to = (r["action"].get(side) or {}).get("escalate") or []
                per_stage.setdefault(r["stage"], set()).update(to)
        self.assertEqual({k: sorted(v) for k, v in per_stage.items()},
                         {0: ["Wanda"], 2: ["Jarvis", "Wanda"], 3: ["Jarvis", "Wanda"], 4: ["Jarvis", "Wanda"], 5: ["Jarvis", "Wanda"]})
        self.assertEqual(sorted(sw["clocks"]), ["0", "2", "3", "4", "5"])

    def test_sweep_py_hands_over_an_ESCALATED_envelope_and_dume_folds_it(self):
        src = (ENGINE / "bifrost" / "sweep.py").read_text(encoding="utf-8")
        self.assertIn('"kind": "ESCALATED", "to": to, "live": ', src)
        dume = (ENGINE / "bifrost" / "dume.py").read_text(encoding="utf-8")
        self.assertIn('ev["kind"] == "ESCALATED"', dume)
        self.assertIn('st["work_state"], st["escalated_to"] = "escalated", ev.get("to")', dume)


if __name__ == "__main__":
    unittest.main()
