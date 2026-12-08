"""Row 2053 (follow-up of row 1940, PR #863): three edges of the pick-up owner gate that already hold and were pinned by no test.
AP1 a row with no owner does not change the exit code of kv_exit. AP2 a stopped ticket is not gated by the owner (reentry_tick). AP3 a stage-2 ticket is not gated by the owner."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pickup_path  # noqa: E402
import reentry_tick  # noqa: E402
from bifrost import kv_pickup_plan  # noqa: E402
from tests.test_pickup_path_stopped_lead import RESUME_HEAD, STOP, go, row  # noqa: E402

OWNER_WORDS = "KV row owner"


def facts_of(stage, **more):
    out, _, _ = go({"7": row(stage, **more)}, ["7"], {"7": ["cap"]}, "cap", apply=False)
    return out, out["rows"][0]


class Pins(unittest.TestCase):
    def test_a_no_owner_row_does_not_change_the_exit_code(self):
        out, r = facts_of(1)      # a stage-1 row, claim lead cap, no owner key
        self.assertEqual(r["action"], "pick")
        self.assertEqual(r.get("not_checked"), [kv_pickup_plan.NC_OWNER])      # the one owner line
        self.assertEqual(pickup_path.kv_exit(out), 0)      # a row that is otherwise clean keeps exit 0
        other = {"rows": [dict(r, not_checked=[kv_pickup_plan.NC_OWNER, "NOT CHECKED: something else"])]}
        self.assertEqual(pickup_path.kv_exit(other), 2)      # any other NOT CHECKED line still gives 2

    def test_a_stopped_ticket_is_not_gated_by_the_owner(self):
        _, f = facts_of(1, owner="banner", stopped=STOP)
        r = {"7": {"row": 7, "stage": 1, "stage_numbering": 2, "owner": "banner", "stopped": dict(STOP, at=1000)}}
        got = reentry_tick.plan(r, ["7"], {"7": f["facts"]}, "cap", 0, 10)
        self.assertEqual([s for s in got["skipped"] if OWNER_WORDS in " ".join(s["why"])], [])      # 0 owner skips
        self.assertEqual(got["enter"], [{"lead": "cap", "ticket": "7", "re_entry": True}])      # 1 re-entry

    def test_a_stage_2_ticket_is_not_gated_by_the_owner(self):
        out, r = facts_of(2, owner="banner", entry_head=RESUME_HEAD)
        self.assertEqual(r["action"], "resume")
        self.assertNotIn(OWNER_WORDS, str(r.get("skipped", "")))      # 0 owner skips at stage 2
        self.assertNotIn(kv_pickup_plan.NC_OWNER, r.get("not_checked") or [])


if __name__ == "__main__":
    unittest.main()
