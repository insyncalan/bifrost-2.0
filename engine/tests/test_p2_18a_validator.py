"""P2-18a-1: the row validator for rules/transitions.json, engine/rules/sweep.json and qa.json.
Run: cd engine && python3 -m unittest tests.test_p2_18a_validator"""
import copy
import json
import unittest
from pathlib import Path

from bifrost import rowcheck

REPO = Path(__file__).resolve().parents[2]
TRANS = json.loads((REPO / "rules" / "transitions.json").read_text())
SWEEP = json.loads((REPO / "engine" / "rules" / "sweep.json").read_text())
QA = json.loads((REPO / "engine" / "rules" / "qa.json").read_text())


def one_line(case, problems, *words):
    case.assertEqual(len(problems), 1, problems)
    line = problems[0]
    case.assertNotIn("\n", line)
    for w in words:
        case.assertIn(w, line)


class TestRowValidator(unittest.TestCase):
    def test_shipped_files_pass(self):
        self.assertEqual(rowcheck.check_shipped(REPO), [])
        self.assertEqual(rowcheck.check_transitions(TRANS, "transitions.json"), [])
        self.assertEqual(rowcheck.check_sweep(SWEEP, "sweep.json"), [])
        self.assertEqual(rowcheck.check_qa(QA, "qa.json"), [])

    def test_transitions_unknown_key_refused_with_one_line(self):
        b = copy.deepcopy(TRANS)
        b["rows"][2]["evnt"] = "x"
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json", b["rows"][2]["id"], "evnt")

    def test_transitions_unknown_when_key_refused(self):
        b = copy.deepcopy(TRANS)
        b["rows"][4]["when"]["bogus"] = True
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json", b["rows"][4]["id"], "bogus")

    def test_transitions_unknown_top_key_refused(self):
        b = copy.deepcopy(TRANS)
        b["extra"] = 1
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json", "extra")

    def test_transitions_wrong_type_refused_with_one_line(self):
        b = copy.deepcopy(TRANS)
        b["rows"][1]["from"] = "0"
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json", b["rows"][1]["id"], "from")

    def test_transitions_bool_is_not_a_string(self):
        b = copy.deepcopy(TRANS)
        b["rows"][1]["to"] = True
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), b["rows"][1]["id"], "to")

    def test_transitions_missing_id_refused_with_one_line(self):
        b = copy.deepcopy(TRANS)
        del b["rows"][3]["id"]
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json", "row 4", "id")

    def test_transitions_missing_other_key_refused(self):
        b = copy.deepcopy(TRANS)
        del b["rows"][3]["event"]
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), b["rows"][3]["id"], "event")

    def test_transitions_duplicate_id_refused(self):
        b = copy.deepcopy(TRANS)
        b["rows"][5]["id"] = b["rows"][0]["id"]
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), b["rows"][0]["id"], "id")

    def test_sweep_unknown_key_refused(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][1]["acts"] = "x"
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "stage 0 hour 2", "acts")

    def test_sweep_wrong_type_refused(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][1]["stage"] = "0"
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "stage", "row 2")

    def test_sweep_missing_key_refused(self):
        b = copy.deepcopy(SWEEP)
        del b["rungs"][1]["verify"]
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "verify")

    def test_sweep_unknown_action_key_refused(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][5]["action"]["fail"]["zap"] = 1
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "zap")

    def test_sweep_unknown_action_level_key_refused(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][3]["action"]["zip"] = 1
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "zip")

    def test_sweep_unknown_hour_key_refused(self):
        b = copy.deepcopy(SWEEP)
        i = next(i for i, r in enumerate(b["rungs"]) if isinstance(r["hour"], dict))
        b["rungs"][i]["hour"]["step"] = 2
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "step")

    def test_qa_unknown_key_refused(self):
        b = copy.deepcopy(QA)
        b["sizee"] = {}
        one_line(self, rowcheck.check_qa(b, "qa.json"), "qa.json", "sizee")

    def test_qa_wrong_type_refused(self):
        b = copy.deepcopy(QA)
        b["blocking"] = "ci"
        one_line(self, rowcheck.check_qa(b, "qa.json"), "qa.json", "blocking")

    def test_qa_missing_key_refused(self):
        b = copy.deepcopy(QA)
        del b["risks"]
        one_line(self, rowcheck.check_qa(b, "qa.json"), "qa.json", "risks")

    def test_qa_size_wrong_type_refused(self):
        b = copy.deepcopy(QA)
        b["size"]["S"] = "399"
        one_line(self, rowcheck.check_qa(b, "qa.json"), "qa.json", "size", "S")

    def test_not_an_object_refused(self):
        one_line(self, rowcheck.check_qa([], "qa.json"), "qa.json")

    def test_two_problems_give_two_lines(self):
        b = copy.deepcopy(TRANS)
        b["rows"][0]["evnt"] = "x"
        b["rows"][1]["from"] = "0"
        self.assertEqual(len(rowcheck.check_transitions(b, "transitions.json")), 2)

    def test_check_file_reads_a_file_and_refuses_bad_json(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "qa.json"
            p.write_text("{nope")
            one_line(self, rowcheck.check_file(p), "qa.json", "not JSON")
            p.write_text(json.dumps(QA))
            self.assertEqual(rowcheck.check_file(p), [])

    def test_check_file_unknown_file_name_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "other.json"
            p.write_text("{}")
            one_line(self, rowcheck.check_file(p), "other.json")

    def test_check_shipped_reports_a_missing_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            probs = rowcheck.check_shipped(Path(d))
            self.assertEqual(len(probs), 3)


if __name__ == "__main__":
    unittest.main()
