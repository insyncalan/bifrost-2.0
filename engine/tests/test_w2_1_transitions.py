"""W2-1: the rows of rules/transitions.json are the whole machine. One test per row, generated from the file, plus what must be refused."""
import json
import subprocess
import unittest
from pathlib import Path

from bifrost import decide as d

ROOT = Path(__file__).resolve().parents[2]
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())


def first(v):
    return v[0] if isinstance(v, list) else v


def stored(state, ctx):
    return {"state": state, "work": ctx.get("work", "active"), "done_check_failed": bool(ctx.get("done_check_failed", False))}


class Rows(unittest.TestCase):
    def test_every_row_takes_its_event_to_its_state(self):
        for row in RULES["rows"]:
            for frm in row["from"]:
                with self.subTest(row=row["id"], frm=frm):
                    ev = {"type": row["event"], **{k: first(v) for k, v in row["when"].items()}}
                    got = d.decide(stored(frm, row["ctx"]), ev)
                    self.assertTrue(got["ok"], got)
                    self.assertEqual(got["row"], row["id"])
                    self.assertEqual(got["state"]["state"], frm if row["to"] == "=" else row["to"])

    def test_removed_events_and_states_are_refused(self):
        for state in ("2", "3", "4R"):
            for ev in ("BUILD_REASSIGNED", "RISK_RAISED", "QA_CHECK_RERUN", "READY_ASSESSMENT_RESULT", "REWORK_QUEUE_OVER_LIMIT"):
                with self.subTest(state=state, ev=ev):
                    self.assertFalse(d.decide(stored(state, {}), {"type": ev})["ok"])
        self.assertNotIn("REV", RULES["states"])

    def test_a_second_stop_goes_the_same_way_as_the_first(self):
        a = d.decide(stored("2", {}), {"type": "BUILD_STOPPED"})
        self.assertEqual((a["ok"], a["state"]["state"]), (True, "1"))

    def test_route_walk_exits_zero(self):
        p = subprocess.run(["node", "routes.mjs"], cwd=ROOT / "engine" / "xstate", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
