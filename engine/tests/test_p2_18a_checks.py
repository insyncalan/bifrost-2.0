"""P2-18a-11: the row checks the first validator left open: unknown `to`, empty sweep texts, unreachable states.
Run: cd engine && python3 -m unittest tests.test_p2_18a_checks"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from bifrost import rowcheck

REPO = Path(__file__).resolve().parents[2]
TRANS = json.loads((REPO / "rules" / "transitions.json").read_text())
SWEEP = json.loads((REPO / "engine" / "rules" / "sweep.json").read_text())


def one_line(case, problems, *words):
    case.assertEqual(len(problems), 1, problems)
    case.assertNotIn("\n", problems[0])
    for w in words:
        case.assertIn(w, problems[0])


class TestRowChecks(unittest.TestCase):
    def test_shipped_files_pass(self):
        self.assertEqual(rowcheck.check_shipped(REPO), [])
        self.assertEqual(rowcheck.check_reached(TRANS, "transitions.json"), [])

    def test_unknown_to_refused_with_one_line(self):
        b = copy.deepcopy(TRANS)
        b["rows"][2]["to"] = "9"
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json: row " + b["rows"][2]["id"] + ": to", '"9"')

    def test_unknown_to_exact_line(self):
        b = copy.deepcopy(TRANS)
        b["rows"][2]["to"] = "9"
        self.assertEqual(rowcheck.check_transitions(b, "t.json"), [f't.json: row {b["rows"][2]["id"]}: to "9" is not a state in states (use = to stay)'])

    def test_reach_skips_a_row_whose_to_is_no_string(self):
        b = copy.deepcopy(TRANS)
        b["rows"][1]["to"] = ["0"]
        self.assertEqual(rowcheck.check_reached(b, "t.json"), [])

    def test_missing_states_gives_no_to_lines(self):
        b = copy.deepcopy(TRANS)
        del b["states"]
        self.assertEqual(rowcheck.check_transitions(b, "t.json"), ["t.json: missing key states"])

    def test_states_a_list_gives_no_to_lines(self):
        b = copy.deepcopy(TRANS)
        b["states"] = []
        self.assertEqual(rowcheck.check_transitions(b, "t.json"), ["t.json: states must be an object"])

    def test_equals_sign_is_allowed(self):
        self.assertTrue(any(r["to"] == "=" for r in TRANS["rows"]))
        self.assertEqual(rowcheck.check_transitions(TRANS, "transitions.json"), [])

    def test_non_string_to_gets_only_the_type_line(self):
        b = copy.deepcopy(TRANS)
        b["rows"][1]["to"] = 5
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "to must be a string")

    def test_empty_sweep_texts_refused(self):
        for key in ("gather", "act", "verify"):
            b = copy.deepcopy(SWEEP)
            b["rungs"][1][key] = "  "
            self.assertEqual(rowcheck.check_sweep(b, "sweep.json"),
                             ["sweep.json: row 2 (stage 0 hour 2): %s must not be empty" % key])

    def test_state_with_no_way_in_reported(self):
        b = copy.deepcopy(TRANS)
        b["states"]["ORPHAN"] = "Orphan"
        one_line(self, rowcheck.check_reached(b, "transitions.json"), "transitions.json: state ORPHAN", "not reached")

    def test_cut_chain_reported(self):
        b = copy.deepcopy(TRANS)
        b["rows"] = [r for r in b["rows"] if r["to"] != "5"]
        got = rowcheck.check_reached(b, "transitions.json")
        self.assertIn("transitions.json: state 5 is not reached from none", got)
        self.assertIn("transitions.json: state 6 is not reached from none", got)

    def test_equals_row_does_not_open_a_way(self):
        b = copy.deepcopy(TRANS)
        b["states"]["ORPHAN"] = "Orphan"
        b["rows"].append({"id": "X1", "from": ["ORPHAN"], "event": "E", "when": {}, "ctx": {}, "to": "=", "effect": {}, "design": ""})
        self.assertEqual(rowcheck.check_reached(b, "t.json"), ["t.json: state ORPHAN is not reached from none"])

    def test_check_file_runs_the_reach_check(self):
        b = copy.deepcopy(TRANS)
        b["states"]["ORPHAN"] = "Orphan"
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "transitions.json"
            f.write_text(json.dumps(b))
            one_line(self, rowcheck.check_file(f), "state ORPHAN")

    def test_bad_shape_gives_no_reach_lines(self):
        self.assertEqual(rowcheck.check_reached({"states": [], "rows": 3}, "t"), [])
        self.assertEqual(rowcheck.check_reached([], "t"), [])

    def test_sweep_non_string_texts_get_only_the_type_line(self):
        for key, bad in (("gather", 5), ("act", None), ("verify", ["x"])):
            b = copy.deepcopy(SWEEP)
            b["rungs"][1][key] = bad
            self.assertEqual(rowcheck.check_sweep(b, "s.json"), [f"s.json: row 2 (stage 0 hour 2): {key} must be a string"])

    def test_reach_states_not_a_dict_gives_no_lines(self):
        self.assertEqual(rowcheck.check_reached({"states": ["A", "B"], "rows": TRANS["rows"]}, "t"), [])

    def test_reach_rows_not_a_list_gives_no_lines(self):
        self.assertEqual(rowcheck.check_reached({"states": {"none": "N", "1": "One"}, "rows": {"a": 1}}, "t"), [])
        self.assertEqual(rowcheck.check_reached({"states": {"none": "N", "1": "One"}, "rows": 3}, "t"), [])

    def test_reach_row_not_a_dict_is_skipped_without_crash(self):
        b = {"states": {"none": "N", "1": "One", "2": "Two"},
             "rows": ["x", 5, None, ["from"], {"from": ["none"], "to": "1"}]}
        self.assertEqual(rowcheck.check_reached(b, "t"), ["t: state 2 is not reached from none"])

    def test_reach_from_not_a_list_is_skipped(self):
        b = {"states": {"none": "N", "1": "One"}, "rows": [{"from": "none", "to": "1"}]}
        self.assertEqual(rowcheck.check_reached(b, "t"), ["t: state 1 is not reached from none"])
        b["rows"] = [{"from": {"none": 1}, "to": "1"}, {"to": "1"}]
        self.assertEqual(rowcheck.check_reached(b, "t"), ["t: state 1 is not reached from none"])


if __name__ == "__main__":
    unittest.main()
