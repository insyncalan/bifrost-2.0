"""W6-1: the three dropped rules stay dropped (#418): queue-over-5 escalation, 24 h decision timer, fix-diff-only read."""
import json
import unittest
from pathlib import Path

from bifrost import rework as rw

RULES = json.loads((Path(__file__).resolve().parents[2] / "rules" / "transitions.json").read_text())["rows"]
G = "b" * 40
F = "a" * 40
GOOD = {k: G for k in rw.PROOFS}
TIMER_KEYS = ("timer", "timer_h", "timeout", "after", "deadline", "hours", "expires", "ttl")


class Dropped(unittest.TestCase):
    def test_no_queue_over_event_in_the_transition_rules(self):
        text = json.dumps(RULES)
        for name in ("QUEUE_OVER", "REWORK_QUEUE_OVER_LIMIT"):
            self.assertNotIn(name, text, name)
        self.assertFalse([r["id"] for r in RULES if "QUEUE_OVER" in r["event"]])

    def test_a_sixth_ticket_in_rework_does_not_escalate(self):
        evs = [rw.submit(str(1700 + i), F, G, ["a.py"], ["a.py"], GOOD, G) for i in range(6)]
        self.assertEqual(len(evs), 6)
        for ev in evs:
            self.assertEqual(ev["type"], "REWORK_SUBMITTED")
            self.assertEqual(ev["result"], "pass")
            self.assertFalse({"alert", "escalate", "escalation"} & set(ev), ev)

    def test_no_timer_key_on_the_4r_rows(self):
        rows = [r for r in RULES if "4R" in r["from"] or r["to"] == "4R"]
        self.assertTrue(rows)
        for r in rows:
            for part in (r, r.get("when") or {}, r.get("effect") or {}, r.get("ctx") or {}):
                bad = [k for k in part if str(k).lower() in TIMER_KEYS]
                self.assertEqual(bad, [], (r["id"], bad))


if __name__ == "__main__":
    unittest.main()
