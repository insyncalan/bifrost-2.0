"""P6-05 (plan, "P6 QA"): read_scope, the delta read on new commits. A pure function: no git, the caller supplies is_ancestor. One test per case, plus the
validation message, the calls made to is_ancestor, and that nothing handed in is changed."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
from bifrost import qa  # noqa: E402

A, B, BASE = "a" * 40, "b" * 40, "0" * 40


class ReadScope(unittest.TestCase):
    def test_prior_read_that_is_an_ancestor_reads_only_the_new_commits(self):
        self.assertEqual(qa.read_scope(A, B, lambda a, b: True, base=BASE), (A, B))

    def test_no_prior_read_reads_the_full_range(self):
        self.assertEqual(qa.read_scope(None, B, lambda a, b: True, base=BASE), (BASE, B))

    def test_prior_read_that_is_not_an_ancestor_reads_the_full_range(self):
        self.assertEqual(qa.read_scope(A, B, lambda a, b: False, base=BASE), (BASE, B))

    def test_same_head_reads_nothing(self):
        self.assertIsNone(qa.read_scope(B, B, lambda a, b: True, base=BASE))

    def test_a_head_that_is_not_a_full_sha_is_refused_with_its_message(self):
        for prior, new, text in ((A, "abc123", "the new head is not a full sha"), (None, "B" * 40, "the new head is not a full sha"),
                                 ("abc123", B, "the prior read head is not a full sha"), (None, B, "the base is not a full sha")):
            with self.assertRaises(ValueError) as cm:
                qa.read_scope(prior, new, lambda a, b: True, base="short" if text.startswith("the base") else BASE)
            self.assertEqual(str(cm.exception), text)

    def test_is_ancestor_is_asked_once_with_prior_then_new(self):
        calls = []
        qa.read_scope(A, B, lambda a, b: calls.append((a, b)) or True, base=BASE)
        self.assertEqual(calls, [(A, B)])

    def test_is_ancestor_is_not_asked_without_a_prior_read_or_with_equal_heads(self):
        def boom(a, b):
            raise AssertionError("is_ancestor must not be called")
        self.assertEqual(qa.read_scope(None, B, boom, base=BASE), (BASE, B))
        self.assertIsNone(qa.read_scope(B, B, boom, base=BASE))

    def test_nothing_handed_in_is_changed(self):
        seen = []
        before = (A, B, BASE)
        qa.read_scope(A, B, lambda a, b: seen.append(1) or True, base=BASE)
        self.assertEqual((A, B, BASE), before)
        self.assertEqual(seen, [1])


if __name__ == "__main__":
    unittest.main()
