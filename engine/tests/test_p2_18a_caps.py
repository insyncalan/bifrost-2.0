"""P2-18a-4: a QA fail counts as a Build round, and the caps (Build 3, READ 2, merge refusals 2) are read from rules/qa.json, not typed in code.
Run: cd engine && python3 -m unittest tests.test_p2_18a_caps"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from bifrost import build, rowcheck

REPO = Path(__file__).resolve().parents[2]
QA_FILE = REPO / "engine" / "rules" / "qa.json"
QA = json.loads(QA_FILE.read_text())
T0 = 1_800_000_000


def exit_fail():
    return {"kind": "BUILD_EXIT_CHECKED", "result": "fail"}


def qa_fail():
    return {"kind": "QA_FAILED", "failed": ["ci"], "checks": {"ci": "fail"}}


def file_with(caps, d):
    body = copy.deepcopy(QA)
    body["caps"] = caps
    p = Path(d) / "qa.json"
    p.write_text(json.dumps(body))
    return str(p)


class TestCapsInRules(unittest.TestCase):
    def test_shipped_caps_are_in_the_file(self):
        self.assertEqual(QA["caps"], {"build": 3, "read": 2, "merge_refusals": 2})
        self.assertEqual(rowcheck.check_qa(QA, "qa.json"), [])
        self.assertEqual(build.caps(), QA["caps"])

    def test_third_round_escalates_and_second_does_not(self):
        self.assertIsNone(build.round_limit("1712", [exit_fail(), exit_fail()], build=T0, ts=T0))
        env = build.round_limit("1712", [exit_fail(), exit_fail(), exit_fail()], build=T0, ts=T0)
        self.assertEqual((env["event"]["kind"], env["event"]["rounds"], env["event"]["to"]), ("BUILD_ROUND_LIMIT_HIT", 3, ["Jarvis", "Wanda"]))

    def test_qa_fail_counts_as_a_build_round(self):
        self.assertIn("QA_FAILED", build.ROUND_KINDS)
        self.assertIsNone(build.round_limit("1712", [exit_fail(), qa_fail()], build=T0, ts=T0))
        env = build.round_limit("1712", [exit_fail(), qa_fail(), qa_fail()], build=T0, ts=T0)
        self.assertEqual(env["event"]["rounds"], 3)
        passed = [{"kind": "BUILD_EXIT_CHECKED", "result": "pass"}, {"kind": "QA_PASSED"}]
        self.assertIsNone(build.round_limit("1712", [exit_fail(), qa_fail()] + passed, build=T0, ts=T0))

    def test_cap_is_read_from_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = file_with({"build": 3, "read": 5, "merge_refusals": 7}, d)
            self.assertEqual(build.caps(p), {"build": 3, "read": 5, "merge_refusals": 7})

    def test_changing_the_file_changes_the_cap(self):
        rounds = [exit_fail(), qa_fail()]
        with tempfile.TemporaryDirectory() as d:
            two = file_with({"build": 2, "read": 2, "merge_refusals": 2}, d)
            self.assertEqual(build.round_limit("1712", rounds, build=T0, ts=T0, rules=two)["event"]["rounds"], 2)
            five = file_with({"build": 5, "read": 2, "merge_refusals": 2}, d)
            self.assertIsNone(build.round_limit("1712", rounds * 2, build=T0, ts=T0, rules=five))
            self.assertIsNotNone(build.round_limit("1712", rounds * 3, build=T0, ts=T0, rules=five))

    def test_a_bad_cap_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ({"build": 0, "read": 2, "merge_refusals": 2}, {"build": "3", "read": 2, "merge_refusals": 2}, {"build": 3, "read": 2},
                        {"build": True, "read": 2, "merge_refusals": 2}):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        build.caps(file_with(bad, d))
                    b = copy.deepcopy(QA)
                    b["caps"] = bad
                    self.assertEqual(len(rowcheck.check_qa(b, "qa.json")), 1)


if __name__ == "__main__":
    unittest.main()
