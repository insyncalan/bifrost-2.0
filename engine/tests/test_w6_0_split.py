"""W6-0: the split of a red batch (gap pins next to test_w6_0_batching): the red PR is found wherever it stands, the rest merge, and a PR that failed is never tested again."""
import unittest

from bifrost import merge_path as mp


class Split(unittest.TestCase):
    def test_one_red_pr_fails_alone_at_every_position(self):
        for size in (2, 3, 4, 5):
            for bad in range(size):
                prs = list(range(1, size + 1))
                got = mp.run_queue(prs, lambda g, b=bad + 1: b not in g)
                want = [{"type": "MERGE_FAILED" if p == bad + 1 else "MERGED", "pr": p} for p in prs]
                self.assertEqual(got["events"], want, (size, bad + 1))

    def test_two_red_prs_in_one_batch_both_fail_and_the_rest_merge(self):
        got = mp.run_queue([1, 2, 3, 4, 5], lambda g: not ({2, 5} & set(g)))
        self.assertEqual([e["type"] for e in got["events"]], ["MERGED", "MERGE_FAILED", "MERGED", "MERGED", "MERGE_FAILED"])

    def test_the_fixture_takes_five_combined_runs(self):
        # [101,102,103] red; [101] green; [102,103] red; [102] red; [103] green
        self.assertEqual(mp.run_queue([101, 102, 103], lambda g: 102 not in g)["runs"], 5)

    def test_a_failed_pr_is_never_in_a_later_run(self):
        seen = []

        def ci(group):
            seen.append(list(group))
            return 102 not in group
        mp.run_queue([101, 102, 103], ci)
        after = seen[seen.index([102]) + 1:]
        self.assertTrue(after)
        self.assertTrue(all(102 not in g for g in after), seen)


if __name__ == "__main__":
    unittest.main()
