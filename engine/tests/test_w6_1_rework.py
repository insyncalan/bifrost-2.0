"""W6-1: a merge conflict goes to Rework and back to the queue (functional); a feature change holds the row (regression); plus the refusals."""
import json
import unittest
from pathlib import Path

from bifrost import rework as rw

RULES = json.loads((Path(__file__).resolve().parents[2] / "rules" / "transitions.json").read_text())["rows"]
F, G, R = "a" * 40, "b" * 40, "c" * 40
GOOD = {k: G for k in rw.PROOFS}


def row(state, event, **when):
    """The one row of rules/transitions.json for this state, event and result."""
    hit = [r for r in RULES if state in r["from"] and r["event"] == event and all(r["when"].get(k) == v for k, v in when.items())]
    assert len(hit) == 1, (state, event, hit)
    return hit[0]


class Rework(unittest.TestCase):
    def sub(self, **kw):
        a = dict(ticket="1712", failed_head=F, fixed_head=G, pr_files=["a.py", "t.py"], fix_files=["a.py"], proofs=GOOD, read_head=G)
        a.update(kw)
        return rw.submit(a["ticket"], a["failed_head"], a["fixed_head"], a["pr_files"], a["fix_files"], a["proofs"], a["read_head"])

    def test_a_conflict_goes_to_rework_and_a_passing_fix_goes_back_to_the_queue(self):
        self.assertEqual(row("4", "MERGE_FAILED")["to"], "4R")
        ev = self.sub()
        self.assertEqual((ev["type"], ev["result"], ev["reasons"]), ("REWORK_SUBMITTED", "pass", []))
        self.assertEqual(row("4R", "REWORK_SUBMITTED", result=ev["result"])["to"], "4")

    def test_a_failing_fix_stays_in_rework(self):
        ev = self.sub(proofs=dict(GOOD, named_tests=F))
        self.assertEqual((ev["result"], ev["reasons"]), ("fail", ["named_tests not passed on the fixed head"]))
        self.assertEqual(row("4R", "REWORK_SUBMITTED", result="fail")["to"], "4R")

    def test_a_feature_change_holds_the_row_and_tells_wanda_and_alan(self):
        ev, notice = rw.feature_change_needed("1712", G, "needs a new column")
        self.assertEqual((ev["type"], notice["to"]), ("FEATURE_CHANGE_NEEDED", ["Wanda", "Alan"]))
        t = row("4R", "FEATURE_CHANGE_NEEDED")
        self.assertEqual((t["to"], t["effect"]["work"]), ("4R", "hold"))
        d = row("4R", "DECISION_RECORDED", route="build_lead")                         # the list holds one decision row (T24); only Wanda or Alan decide
        self.assertEqual((d["when"]["actor"], d["to"]), (["Wanda", "Alan"], "2"))

    def test_a_file_outside_the_pr_a_missing_proof_a_stale_read_or_no_new_commit_is_refused(self):
        self.assertIn("file not in the PR: x.py", self.sub(fix_files=["a.py", "x.py"])["reasons"])
        self.assertIn("honesty not passed on the fixed head", self.sub(proofs={"named_tests": G, "affected_tests": G})["reasons"])
        self.assertIn("no read approval on the fixed head", self.sub(read_head=R)["reasons"])
        self.assertIn("no new commit on the PR", self.sub(fixed_head=F, read_head=F, proofs={k: F for k in rw.PROOFS})["reasons"])
        self.assertIn("head is not a full sha", self.sub(fixed_head="short")["reasons"])
        self.assertEqual(self.sub(proofs=None)["result"], "fail")

    def test_files_that_are_not_lists_give_a_fail_with_a_reason_and_never_raise(self):
        for bad in (None, 5, "a.py", [["a"]], [{}], ["a", 1]):
            for kw in ({"pr_files": bad}, {"fix_files": bad}):
                ev = self.sub(**kw)
                self.assertEqual(ev["result"], "fail", kw)
                self.assertIn("the PR files or the fix files were not read as lists", ev["reasons"])

    def test_the_dropped_rules_are_gone(self):
        for name in ("alerts", "QUEUE_LIMIT", "WAIT", "fix_read_order"):
            self.assertFalse(hasattr(rw, name), name)


if __name__ == "__main__":
    unittest.main()
