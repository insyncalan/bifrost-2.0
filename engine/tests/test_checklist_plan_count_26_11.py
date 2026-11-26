"""W1 order 26-11 (one count): CHECKLIST.json's `passes` is true exactly where the plan's [FDE] box is [x], for every id both hold.
A box that is [x] with passes false, or [ ] with passes true, is a disagreement and is listed by id. A plan id the list does not hold is not judged here
(test_checklist_json says that one). Where the plan is not here it is a SKIP with its reason, never a pass."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "CHECKLIST.json"
PLAN = ROOT.parent / "docs" / "bifrost-2.0-build-plan-24-11.md"
BOX = re.compile(r"^- \[([ x])\] (\S+)(?: \[P\])? \[FDE\] ", re.M)      # moved with Alan R4 (26-11 ~13:28, Wanda WO-M23573; Jarvis WO-M23583): the [P] tag after the id: was r"^- \[([ x])\] (\S+) \[FDE\] "


def boxes(plan_text):
    return {i: mark == "x" for mark, i in BOX.findall(plan_text)}


def disagreements(items, box):
    out = []
    for it in items:
        if it["id"] in box and it["passes"] is not box[it["id"]]:
            out.append(f"{it['id']}: plan {'[x]' if box[it['id']] else '[ ]'}, passes {str(it['passes']).lower()}")
    return out


class OneCount(unittest.TestCase):
    def test_passes_is_true_exactly_where_the_plan_box_is_ticked(self):
        if not PLAN.is_file():
            self.skipTest(f"{PLAN} is not here: the boxes are not compared")
        items = json.loads(LIST.read_text(encoding="utf-8"))["items"]
        self.assertEqual(disagreements(items, boxes(PLAN.read_text(encoding="utf-8"))), [])

    def test_the_rule_itself(self):
        box = boxes("- [x] 1.1 [FDE] a\n- [ ] 1.2 [FDE] b\n- [x] 1.3 b [FDE] not a box\n  - [x] 1.4 [FDE] indented, not a box\n")
        self.assertEqual(box, {"1.1": True, "1.2": False})
        good = [{"id": "1.1", "passes": True}, {"id": "1.2", "passes": False}, {"id": "9.9", "passes": True}]
        self.assertEqual(disagreements(good, box), [])
        self.assertEqual(disagreements([{"id": "1.1", "passes": False}], box), ["1.1: plan [x], passes false"])
        self.assertEqual(disagreements([{"id": "1.2", "passes": True}], box), ["1.2: plan [ ], passes true"])
        self.assertEqual(disagreements([{"id": "1.2", "passes": 1}], box), ["1.2: plan [ ], passes 1"])


if __name__ == "__main__":
    unittest.main()
