"""P0 flaky (Wanda WO-M85446): test_defect_2229 test_a_failed_output_write_keeps_the_old_file compared os.listdir(d) with a fixed list, but listdir order is the file system's (it dequeued #1460 with ['ro', 'proof.txt']).
The test must pass whatever order the folder is listed in: here it runs with os.listdir forced to the reverse of sorted order."""
import os
import unittest
from unittest import mock

import test_defect_2229 as T

REAL = os.listdir


def reverse_listdir(path="."):
    return sorted(REAL(path), reverse=True)


class ListOrder(unittest.TestCase):
    def test_the_failed_write_test_passes_when_listdir_is_in_reverse_order(self):
        cls = [c for c in vars(T).values() if isinstance(c, type) and issubclass(c, unittest.TestCase) and hasattr(c, "test_a_failed_output_write_keeps_the_old_file")][0]
        res = unittest.TestResult()
        with mock.patch("os.listdir", reverse_listdir):
            cls("test_a_failed_output_write_keeps_the_old_file").run(res)
        self.assertEqual([(str(t), tb[-300:]) for t, tb in res.failures + res.errors], [])
        self.assertEqual(res.skipped, [])      # a skip would hide the check
        self.assertEqual(res.testsRun, 1)


if __name__ == "__main__":
    unittest.main()
