"""P2-18a-4 pins: exact-line tests for build.caps(), build.round_limit() and rowcheck.check_qa() caps.
Run: cd engine && python3 -m unittest tests.test_p2_18a_caps_pins"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from bifrost import build, rowcheck

QA = json.loads((Path(__file__).resolve().parents[1] / "rules" / "qa.json").read_text())
T0 = 1_800_000_000
GOOD = {"build": 3, "read": 2, "merge_refusals": 2}


def write(d, body):
    p = Path(d) / "qa.json"
    p.write_text(json.dumps(body))
    return str(p)


def fail():
    return {"kind": "BUILD_EXIT_CHECKED", "result": "fail"}


class TestCapsPins(unittest.TestCase):
    def test_an_extra_key_in_caps_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                build.caps(write(d, dict(QA, caps=dict(GOOD, extra=1))))

    def test_caps_that_is_not_a_dict_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ([3, 2, 2], "3,2,2", None, 3):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        build.caps(write(d, dict(QA, caps=bad)))

    def test_missing_or_null_caps_raises_and_never_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            gone = {k: v for k, v in QA.items() if k != "caps"}
            for body in (gone, dict(QA, caps=None)):
                p = write(d, body)
                with self.subTest(body=sorted(body)):
                    with self.assertRaises(ValueError):
                        build.caps(p)
                    with self.assertRaises(ValueError):
                        build.round_limit("1712", [fail()] * 3, build=T0, ts=T0, rules=p)

    def test_check_qa_caps_block_is_required(self):
        b = copy.deepcopy(QA)
        del b["caps"]
        self.assertEqual(rowcheck.check_qa(b, "qa.json"), ["qa.json: missing key caps"])

    def test_check_qa_build_is_required(self):
        b = copy.deepcopy(QA)
        del b["caps"]["build"]
        self.assertEqual(rowcheck.check_qa(b, "qa.json"), ["qa.json: caps: missing key build"])

    def test_check_qa_read_is_required(self):
        b = copy.deepcopy(QA)
        del b["caps"]["read"]
        self.assertEqual(rowcheck.check_qa(b, "qa.json"), ["qa.json: caps: missing key read"])

    def test_the_cap_is_checked_at_5(self):
        with tempfile.TemporaryDirectory() as d:
            p = write(d, dict(QA, caps=dict(GOOD, build=5)))
            self.assertIsNone(build.round_limit("1712", [fail()] * 4, build=T0, ts=T0, rules=p))
            env = build.round_limit("1712", [fail()] * 5, build=T0, ts=T0, rules=p)
            self.assertEqual(env["event"]["rounds"], 5)

    def test_a_cap_of_2_in_the_file_is_the_round_limit(self):
        """End to end through build.py: round_limit reads the Build cap from the file it is given, not a built-in 3."""
        with tempfile.TemporaryDirectory() as d:
            p = write(d, dict(QA, caps=dict(GOOD, build=2)))
            self.assertIsNone(build.round_limit("1712", [fail()], build=T0, ts=T0, rules=p))
            self.assertEqual(build.round_limit("1712", [fail()] * 2, build=T0, ts=T0, rules=p)["event"]["rounds"], 2)

    def test_check_qa_caps_of_1_2_2_are_valid(self):
        b = copy.deepcopy(QA)
        b["caps"] = {"build": 1, "read": 2, "merge_refusals": 2}
        self.assertEqual(rowcheck.check_qa(b, "qa.json"), [])

    def test_check_qa_refuses_a_cap_of_0_for_each_of_the_three_caps(self):
        for k in ("build", "read", "merge_refusals"):
            with self.subTest(cap=k):
                b = copy.deepcopy(QA)
                b["caps"] = dict(GOOD, **{k: 0})
                self.assertEqual(rowcheck.check_qa(b, "qa.json"), [f"qa.json: caps: {k} must be at least 1"])

    def test_a_cap_of_1_is_valid_for_each_of_the_three_caps(self):
        """'At least 1' means 1 is accepted: each cap alone at 1 is read back as 1."""
        for k in ("build", "read", "merge_refusals"):
            with tempfile.TemporaryDirectory() as d:
                p = write(d, dict(QA, caps=dict(GOOD, **{k: 1})))
                self.assertEqual(build.caps(p)[k], 1)
                self.assertEqual(build.caps(p), dict(GOOD, **{k: 1}))

    def test_a_cap_of_0_is_refused_for_each_of_the_three_caps(self):
        for k in ("build", "read", "merge_refusals"):
            with tempfile.TemporaryDirectory() as d:
                p = write(d, dict(QA, caps=dict(GOOD, **{k: 0})))
                with self.assertRaises(ValueError):
                    build.caps(p)

    def test_a_passing_pre_ci_does_not_count_as_a_build_round(self):
        """Only a FAILED pre-CI is a round: two failed exit checks and a passing pre-CI stay under the cap of 3."""
        passed = {"kind": "PRE_CI_RECORDED", "result": "pass"}
        self.assertIsNone(build.round_limit("1712", [fail(), fail(), passed], build=T0, ts=T0))
        failed = {"kind": "PRE_CI_RECORDED", "result": "fail"}
        self.assertEqual(build.round_limit("1712", [fail(), fail(), failed], build=T0, ts=T0)["event"]["rounds"], 3)


if __name__ == "__main__":
    unittest.main()
