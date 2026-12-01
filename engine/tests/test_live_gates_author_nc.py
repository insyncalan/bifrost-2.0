"""pr_author given as the text 'not checked' (the collector's word for an unread author) is NOT GIVEN: same as an absent key."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import live_gates as lg  # noqa: E402
from tests.test_live_gates import facts, row, comment, NOW, NC  # noqa: E402


def read_gate(author="absent", login="reader-a", by="reader-a"):
    f = facts(reads=[comment("READ 12 aaaaaaaa APPROVE (%s, x) ok" % by, login=login)])
    if author == "absent":
        del f["pr_author"]
    else:
        f["pr_author"] = author
    return lg.open_gates(row(owner="owner-x"), f, NOW)


class AuthorNC(unittest.TestCase):
    def test_nc_text_counts_no_read(self):
        out = read_gate("not checked")
        self.assertEqual(out["gates"]["read"], NC)
        self.assertIn("PR author", out["basis"]["read"])

    def test_real_author_excludes_own_read(self):
        self.assertEqual(read_gate("reader-a")["gates"]["read"], NC)

    def test_different_real_reader_counts(self):
        self.assertEqual(read_gate("builder-b")["gates"]["read"], "pass")

    def test_nc_text_with_case_and_spaces_same(self):
        self.assertEqual(read_gate(" Not Checked "), read_gate("not checked"))

    def test_absent_key_same_as_nc_text(self):
        self.assertEqual(read_gate("absent"), read_gate("not checked"))
        self.assertEqual(read_gate("absent")["gates"]["read"], NC)


if __name__ == "__main__":
    unittest.main()
