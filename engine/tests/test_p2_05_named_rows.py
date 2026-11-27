"""P2-05: the rows the plan box names exist in rules/transitions.json with the stated from/event/to.
Run: cd engine && python3 -m unittest tests.test_p2_05_named_rows"""
import copy
import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES_PATH = Path(os.environ.get("P2_05_RULES", ROOT / "rules" / "transitions.json"))

# (label, from, event, to, extra when/effect checks) as named by the plan box and the design list
NAMED = [
    ("PR_REVERTED on Merged -> 2 Build, original lead, fresh branch from main",
     "5", "PR_REVERTED", "2", {"effect": {"lead": "original", "branch": "fresh_from_main"}}),
    ("DECISION_RECORDED other route -> 0 Backlog as a new ticket",
     "4R", "DECISION_RECORDED", "0", {"when": {"route": "other_route"}, "effect": {"new_ticket": True}}),
    ("PR_REVERTED on Released -> Reverted after release plus new ticket",
     "6", "PR_REVERTED", "REV", {"effect": {"new_ticket": True}}),
]


def find(rules, frm, event, when=None):
    return [r for r in rules["rows"] if frm in r["from"] and r["event"] == event
            and all(r.get("when", {}).get(k) == v for k, v in (when or {}).items())]


def problems(rules):
    out = []
    for label, frm, event, to, extra in NAMED:
        rows = find(rules, frm, event, extra.get("when"))
        if len(rows) != 1:
            out.append(f"{label}: {len(rows)} rows found")
            continue
        r = rows[0]
        if r["to"] != to:
            out.append(f"{label}: to is {r['to']!r}, want {to!r}")
        for k, v in extra.get("effect", {}).items():
            if r["effect"].get(k) != v:
                out.append(f"{label}: effect {k} is {r['effect'].get(k)!r}, want {v!r}")
    return out


class NamedRows(unittest.TestCase):
    def test_named_rows_exist(self):
        self.assertEqual(problems(json.loads(RULES_PATH.read_text())), [])

    def test_check_catches_a_changed_target(self):
        rules = json.loads(RULES_PATH.read_text())
        bad = copy.deepcopy(rules)
        find(bad, "5", "PR_REVERTED")[0]["to"] = "3"
        self.assertTrue(problems(bad))


if __name__ == "__main__":
    unittest.main()
