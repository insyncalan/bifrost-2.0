"""P2-05: rules/transitions.json against the design transition list, row by row (Framework Design, line 300 onward).
Pins from/event/to of every row, and the two effects the design names that the rows did not carry:
2 Build BUILD_REASSIGNED keeps the branch (design: "new lead, branch kept, clock kept");
2 Build BUILD_STOPPED first or hard stop deletes the branch (design: "branch deleted, work bundled").
Run: cd engine && python3 -m unittest tests.test_p2_05_transitions_rows"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULES = json.loads((ROOT / "rules" / "transitions.json").read_text())
ROWS = {r["id"]: r for r in RULES["rows"]}

ALL = ["0", "1", "2", "3", "4", "4R", "5", "6"]
# id: (from, event, to); "=" is the same state
SHAPE = {
    "T01": (["none"], "TICKET_CREATED", "0"),
    "T02": (["0"], "READY_CHECK_FAILED", "0"),
    "T03": (["0"], "READY_CHECK_PASSED", "1"),
    "T04": (["1"], "BODY_CHANGED", "0"),
    "T05": (["1"], "BUILD_ENTRY_CHECKED", "1"),
    "T06": (["1"], "BUILD_ENTRY_CHECKED", "0"),
    "T07": (["1"], "BUILD_ENTRY_CHECKED", "2"),
    "T08": (["2"], "BUILD_REASSIGNED", "2"),
    "T09": (["2"], "BUILD_ROUND_LIMIT_HIT", "2"),
    "T10": (["2"], "BUILD_STOPPED", "1"),
    "T11": (["2"], "BUILD_STOPPED", "0"),
    "T12": (["2"], "BUILD_EXIT_CHECKED", "2"),
    "T13": (["2"], "BUILD_EXIT_CHECKED", "3"),
    "T14": (["2", "3", "4", "4R"], "BODY_CHANGED_IN_FLIGHT", "="),
    "T15": (["3"], "RISK_RAISED", "3"),
    "T16": (["3"], "QA_FAILED", "2"),
    "T17": (["3"], "QA_PASSED", "4"),
    "T18": (["3", "4", "4R"], "HEAD_CHANGED", "="),
    "T19": (["4"], "MERGE_QUEUED", "4"),
    "T20": (["4"], "MERGE_FAILED", "4R"),
    "T21": (["4R"], "REWORK_SUBMITTED", "4R"),
    "T22": (["4R"], "REWORK_SUBMITTED", "4"),
    "T23": (["4R"], "FEATURE_CHANGE_NEEDED", "4R"),
    "T24": (["4R"], "DECISION_RECORDED", "2"),
    "T25": (["4R"], "DECISION_RECORDED", "0"),
    "T26": (["4"], "MERGED", "5"),
    "T27": (["1", "2", "3"], "MERGED", "5"),
    "T28": (["5"], "MERGE_DONE_CHECK_FAILED", "5"),
    "T29": (["5"], "PR_REVERTED", "2"),
    "T30": (["5"], "RELEASE_CHECK_FAILED", "5"),
    "T31": (["5"], "RELEASE_CHECK_PASSED", "6"),
    "T32": (["5"], "RELEASE_CHECK_PASSED", "6"),
    "T33": (["6"], "MAC_CHECK_FAILED", "6"),
    "T38": (["6"], "MAC_NOT_RUN", "6"),
    "T34": (["6"], "PR_REVERTED", "REV"),
    "T35": (ALL, "HOLD_SET", "="),
    "T36": (ALL, "HOLD_RELEASED", "="),
    "T37": (["5"], "RELEASE_PUBLISHED", "5"),
}


class TransitionRows(unittest.TestCase):
    def test_every_design_line_has_its_row_shape(self):
        self.assertEqual(set(ROWS), set(SHAPE))
        for rid, (frm, event, to) in SHAPE.items():
            r = ROWS[rid]
            self.assertEqual((r["from"], r["event"], r["to"]), (frm, event, to), rid)

    def test_build_reassigned_keeps_the_branch(self):
        e = ROWS["T08"]["effect"]
        self.assertIs(e.get("keep_branch"), True)
        self.assertIs(e.get("keep_clock"), True)
        self.assertIs(e.get("new_lead"), True)

    def test_first_or_hard_stop_deletes_the_branch_and_bundles(self):
        e = ROWS["T10"]["effect"]
        self.assertIs(e.get("delete_branch"), True)
        self.assertIs(e.get("bundle"), True)
        self.assertEqual(ROWS["T10"]["when"], {"stop": ["first", "hard_8h"]})


if __name__ == "__main__":
    unittest.main()
