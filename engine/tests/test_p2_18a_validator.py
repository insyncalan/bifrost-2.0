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

    # P2-18a-1: pins for the survivors of the validator read (#239)
    def test_transitions_unknown_effect_key_refused(self):
        b = copy.deepcopy(TRANS)
        b["rows"][2]["effect"]["zap"] = 1
        one_line(self, rowcheck.check_transitions(b, "transitions.json"), "transitions.json", b["rows"][2]["id"], "effect: unknown key", '"zap"')

    def test_transitions_row_not_an_object_refused(self):
        b = copy.deepcopy(TRANS)
        b["rows"][1] = "x"
        self.assertEqual(rowcheck.check_transitions(b, "transitions.json"), ["transitions.json: row 2: not an object"])

    def test_transitions_rows_not_a_list_refused_without_a_crash(self):
        b = copy.deepcopy(TRANS)
        b["rows"] = {"a": 1}
        self.assertEqual(rowcheck.check_transitions(b, "transitions.json"), ["transitions.json: rows must be a list"])

    def test_sweep_row_not_an_object_refused(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][1] = 5
        self.assertEqual(rowcheck.check_sweep(b, "sweep.json"), ["sweep.json: row 2: not an object"])

    def test_sweep_hour_of_wrong_type_refused(self):
        for bad in ("2", True, 1.5, None, [2]):
            with self.subTest(hour=bad):
                b = copy.deepcopy(SWEEP)
                b["rungs"][1]["hour"] = bad
                one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "row 2", "hour must be a whole number or an object of every and from")

    def test_sweep_unknown_pass_key_refused(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][12]["action"]["pass"]["zap"] = 1
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "action.pass", "zap")

    def test_sweep_pass_outcome_missing_key_refused(self):
        b = copy.deepcopy(SWEEP)
        del b["rungs"][12]["action"]["pass"]["escalate"]
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "action.pass", "missing key escalate")

    def test_sweep_fail_outcome_missing_key_refused(self):
        b = copy.deepcopy(SWEEP)
        del b["rungs"][2]["action"]["fail"]["event"]
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "action.fail", "missing key event")

    def test_true_is_no_whole_number(self):
        b = copy.deepcopy(SWEEP)
        b["rungs"][1]["stage"] = True
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "stage must be a whole number")
        b = copy.deepcopy(SWEEP)
        i = next(i for i, r in enumerate(b["rungs"]) if isinstance(r["hour"], dict))
        b["rungs"][i]["hour"]["from"] = True
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "from must be a whole number")
        b["rungs"][i]["hour"]["from"] = 1
        b["rungs"][i]["hour"]["every"] = True
        one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "every must be a whole number")
        b = copy.deepcopy(QA)
        b["size"]["S"] = True
        one_line(self, rowcheck.check_qa(b, "qa.json"), "qa.json", "size", "S must be a whole number")

    def test_every_required_key_is_required(self):
        for k in rowcheck.TRANS_TOP:
            with self.subTest(file="transitions", key=k):
                b = copy.deepcopy(TRANS)
                del b[k]
                one_line(self, rowcheck.check_transitions(b, "transitions.json"), f"missing key {k}")
        for k in rowcheck.SWEEP_TOP:
            with self.subTest(file="sweep", key=k):
                b = copy.deepcopy(SWEEP)
                del b[k]
                one_line(self, rowcheck.check_sweep(b, "sweep.json"), f"missing key {k}")
        for k in rowcheck.SWEEP_RUNG:
            with self.subTest(file="sweep rung", key=k):
                b = copy.deepcopy(SWEEP)
                del b["rungs"][1][k]
                self.assertIn(f"missing key {k}", " ".join(rowcheck.check_sweep(b, "sweep.json")))
        for k in rowcheck.QA_TOP:
            with self.subTest(file="qa", key=k):
                b = copy.deepcopy(QA)
                del b[k]
                one_line(self, rowcheck.check_qa(b, "qa.json"), f"missing key {k}")
        for k in rowcheck.QA_SIZE:
            with self.subTest(file="qa size", key=k):
                b = copy.deepcopy(QA)
                del b["size"][k]
                one_line(self, rowcheck.check_qa(b, "qa.json"), "size", f"missing key {k}")
        for k, (_, req) in rowcheck.TRANS_ROW.items():
            with self.subTest(file="transitions row", key=k):
                b = copy.deepcopy(TRANS)
                del b["rows"][2][k]
                one_line(self, rowcheck.check_transitions(b, "transitions.json"), f"missing key {k}")

    def test_sweep_hour_every_and_from_are_each_required(self):
        for k in ("every", "from"):
            with self.subTest(key=k):
                b = copy.deepcopy(SWEEP)
                i = next(i for i, r in enumerate(b["rungs"]) if isinstance(r["hour"], dict))
                del b["rungs"][i]["hour"][k]
                one_line(self, rowcheck.check_sweep(b, "sweep.json"), "sweep.json", "hour", f"missing key {k}")

    def test_check_file_unreadable_says_cannot_be_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "qa.json"
            p.mkdir()
            self.assertEqual(rowcheck.check_file(p), ["qa.json: cannot be read"])

    def test_sweep_rung_without_hour_is_one_missing_key_line(self):
        b = copy.deepcopy(SWEEP)
        del b["rungs"][1]["hour"]
        problems = rowcheck.check_sweep(b, "sweep.json")
        self.assertEqual(problems, [f"sweep.json: row 2 (stage {b['rungs'][1]['stage']} hour None): missing key hour"])

    def test_empty_row_id_is_labelled_by_position(self):
        b = copy.deepcopy(TRANS)
        b["rows"][1]["id"] = ""
        b["rows"][1]["zap"] = 1
        self.assertEqual(rowcheck.check_transitions(b, "transitions.json"), ['transitions.json: row 2: unknown key "zap"'])

    def test_sweep_hour_object_problem_names_hour(self):
        b = copy.deepcopy(SWEEP)
        i = next(i for i, r in enumerate(b["rungs"]) if isinstance(r["hour"], dict))
        r = b["rungs"][i]
        del r["hour"]["from"]
        where = f"row {i + 1} (stage {r['stage']} hour from None)"
        self.assertEqual(rowcheck.check_sweep(b, "sweep.json"), [f"sweep.json: {where}: hour: missing key from"])

    def test_unknown_key_is_not_ascii_escaped(self):
        b = copy.deepcopy(QA)
        b["\u00e9"] = 1
        self.assertEqual(rowcheck.check_qa(b, "qa.json"), ['qa.json: unknown key "\u00e9"'])
        b = copy.deepcopy(TRANS)
        b["rows"][0]["when"] = {"\u00e9": 1}
        b["rows"][0]["effect"] = {"\u00e9": 1}
        out = rowcheck.check_transitions(b, "transitions.json")
        self.assertTrue(any(l.endswith('when: unknown key "\u00e9"') for l in out), out)
        self.assertTrue(any(l.endswith('effect: unknown key "\u00e9"') for l in out), out)


    def test_effect_allow_list_is_a_closed_set(self):
        expected = {
            "split", "new_ticket", "branch", "pr_draft", "read_required", "keep_clock", "work", "round", "to",
            "no_reset", "void_results", "log", "clear", "lead", "new_ticket_state", "new_window_h",
            "by_eye_required", "bundle", "lock", "retro_feed", "done_check_failed", "new_lead", "p0_fix_ticket",
            "outside_pipeline", "start_clock", "listed", "tech_debt_ticket", "comment", "rerun_checks",
        }
        self.assertEqual(len(rowcheck.TRANS_EFFECT), len(set(rowcheck.TRANS_EFFECT)))
        self.assertEqual(set(rowcheck.TRANS_EFFECT), expected)
        used = {k for r in TRANS["rows"] for k in r["effect"]}
        self.assertEqual(used - expected, set())
        self.assertEqual(expected - used, set())
        b = copy.deepcopy(TRANS)
        b["rows"][0]["effect"]["zap"] = 1
        self.assertEqual(rowcheck.check_transitions(b, "t.json"), [f't.json: row {b["rows"][0]["id"]}: effect: unknown key "zap"'])


if __name__ == "__main__":
    unittest.main()
