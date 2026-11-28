"""P2-18a-6 (tests first): a close row and a closed state, late facts waiting. Names as ruled (PM ruling relayed 28-11 15:45):
CLOSED is a NEW state in `states` and in `final` (final = ["6", "REV", "CLOSED"]); the event is the existing CLOSE (rulesets.py:19) with a reason field
superseded | duplicate | not_planned | shipped, NOT TICKET_CLOSED (that name does not exist). Reason `shipped` is allowed from ANY state (no "shipped only from 6" pin).
Not pinned: that an unknown reason is refused (plan row P2-18a-6 lists the four reasons but states no refusal), who may send CLOSE (no actor ruling for it).
A late fact on a closed row is kept, not applied: the state stays CLOSED and the effect is {"late_fact": True}. Reopen and dispose are not in this row.
New rows are numbered T40 or higher and sit before T34 in file order.
Run: cd engine && python3 -m unittest tests.test_p2_18a_close"""
import json
import re
import subprocess
import unittest

from bifrost import decider

ROOT = decider.ROOT
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())
CLOSE = {"type": "CLOSE"}
OPEN = ("0", "1", "2", "3", "4", "4R", "5", "6")


def st(state, work="active", failed=False):
    return {"state": state, "work": work, "done_check_failed": failed}


class TestCloseRow(unittest.TestCase):
    def test_closed_is_a_state_and_a_final_state(self):
        self.assertIn("CLOSED", RULES["states"])
        self.assertIn("CLOSED", RULES["final"])

    def test_superseded_duplicate_not_planned_close_from_every_open_state(self):
        for reason in ("superseded", "duplicate", "not_planned"):
            for frm in OPEN:
                with self.subTest(reason=reason, frm=frm):
                    got = decider.decide(st(frm), dict(CLOSE, reason=reason))
                    self.assertTrue(got["ok"], got)
                    self.assertEqual(got["state"], st("CLOSED"))
                    self.assertIsNotNone(got["row"])

    def test_shipped_closes_from_released_and_from_a_state_before_release(self):
        for frm in ("6", "2"):
            with self.subTest(frm=frm):
                got = decider.decide(st(frm), dict(CLOSE, reason="shipped"))
                self.assertEqual((got["ok"], got["state"]), (True, st("CLOSED")))

    def test_close_rows_are_t40_or_higher_and_sit_before_t34(self):
        ids = [r["id"] for r in RULES["rows"]]
        new = [r["id"] for r in RULES["rows"] if r["event"] == "CLOSE"]
        self.assertTrue(new)
        for rid in new:
            with self.subTest(row=rid):
                self.assertGreaterEqual(int(re.fullmatch(r"T(\d+)", rid).group(1)), 40)
                self.assertLess(ids.index(rid), ids.index("T34"))

    def test_a_late_fact_is_kept_not_applied(self):
        for ev in ("PR_REVERTED", "HEAD_CHANGED", "BODY_CHANGED"):
            with self.subTest(event=ev):
                got = decider.decide(st("CLOSED"), {"type": ev, "github_fact": True})
                self.assertEqual((got["ok"], got["state"], got.get("effects")), (True, st("CLOSED"), {"late_fact": True}))

    def test_an_ordinary_event_on_a_closed_ticket_is_refused(self):
        got = decider.decide(st("CLOSED"), {"type": "QA_PASSED"})
        self.assertEqual((got["ok"], got["state"], got["refused"]), (False, st("CLOSED"), "no row for state CLOSED and event QA_PASSED"))

    def test_routes_still_reach_every_state_including_closed(self):
        p = subprocess.run(["node", "engine/xstate/routes.mjs"], cwd=ROOT, capture_output=True, text=True)
        out = json.loads(p.stdout)
        self.assertEqual((p.returncode, out["unreachable"], out["dead_ends"]), (0, [], []))
        self.assertIn("CLOSED", out["reachable"])
        self.assertEqual(out["final"], ["6", "REV", "CLOSED"])


if __name__ == "__main__":
    unittest.main()
