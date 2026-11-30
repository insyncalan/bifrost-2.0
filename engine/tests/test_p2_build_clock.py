"""1809 (P2, R2): the hour-1 Build rung asks whether a branch exists. branch_job(facts) is pure: nothing here reads git or a clock."""
import unittest

from bifrost import build_progress as bp


class Branch(unittest.TestCase):
    def test_hour_1_with_no_branch_gets_a_job_to_the_lead(self):
        got = bp.branch_job({"hour": 1, "branch_exists": False})
        self.assertEqual((got["due"], got["jobs"]), (True, [{"to": "lead", "job": "branch_missing"}]))

    def test_hour_1_with_a_branch_gets_no_job(self):
        got = bp.branch_job({"hour": 1, "branch_exists": True})
        self.assertEqual((got["due"], got["jobs"]), (True, []))

    def test_an_unread_branch_fact_is_not_checked(self):
        for facts in ({"hour": 1}, {"hour": 1, "branch_exists": None}, None):
            with self.subTest(facts=facts):
                got = bp.branch_job(facts)
                self.assertEqual((got["action"], got["jobs"]), ("not_checked", []))

    def test_the_job_is_only_for_hour_1(self):
        for h in (0, 2, 4, 5):
            with self.subTest(hour=h):
                got = bp.branch_job({"hour": h, "branch_exists": False})
                self.assertEqual((got["due"], got["jobs"]), (False, []))


if __name__ == "__main__":
    unittest.main()
