"""W5-5 QA Server fixture, the RED side: one test that fails on purpose, so QA's CI intake and the changed-test run see a red head. It exists only for that check and is never merged.
Run: cd engine && python3 -m unittest discover -s tests -t tests -p test_w5_5_qa_red_fixture.py"""
import unittest


class QaFixtureRed(unittest.TestCase):
    def test_this_fails_on_purpose(self):
        self.assertEqual(1 + 1, 3, "fixture: red on purpose")


if __name__ == "__main__":
    unittest.main()
