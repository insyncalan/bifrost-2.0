"""clark-plan #2119: the Dum-E request key of the branch order (pickup_path.request_key) passes Dum-E's key rule for any repo name (a slash in
insyncalan/bifrost-2.0 made Dum-E refuse the 5 bifrost rows in the first live run), the clark key is unchanged, the key is stable and at most 120 characters.
LIMIT: Dum-E's validate lives on the tower (~/wo/dume_queue.py), not in this repo: its key rule is copied here (letters, digits, - _ . : only, at most 120); a change of that rule is not seen by this test."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402

BIFROST, SHA = "insyncalan/bifrost-2.0", "a" * 40


def dume_accepts(key):
    """dume_queue.validate's key rule (copied): len <= 120 and every character a letter, digit or - _ . :"""
    return 0 < len(key) <= 120 and all(ch.isalnum() or ch in "-_.:" for ch in key)


class Key(unittest.TestCase):
    def test_the_key_for_a_bifrost_row_passes_the_dume_key_rule(self):
        key = pickup_path.request_key(BIFROST, "row-2115", SHA)
        self.assertTrue(dume_accepts(key), key)
        self.assertNotIn("/", key)
        self.assertTrue(key.startswith("pickup:insyncalan_bifrost-2.0"))

    def test_the_key_for_a_clark_row_is_unchanged(self):
        self.assertEqual(pickup_path.request_key("code", "row-1415", SHA), "pickup:code:row-1415:" + "a" * 12)

    def test_the_same_row_gives_the_same_key_twice(self):
        self.assertEqual(pickup_path.request_key(BIFROST, "row-2115", SHA), pickup_path.request_key(BIFROST, "row-2115", SHA))

    def test_the_key_is_at_most_120_characters(self):
        for repo in ("x" * 100 + "/y", "o/" + "z" * 300, "code"):
            key = pickup_path.request_key(repo, "row-2115", SHA)
            self.assertLessEqual(len(key), 120)
            self.assertTrue(dume_accepts(key), key)

    def test_two_repos_with_the_same_branch_and_sha_give_different_keys(self):
        self.assertNotEqual(pickup_path.request_key(BIFROST, "row-1", SHA), pickup_path.request_key("insyncalan/other", "row-1", SHA))
        self.assertNotEqual(pickup_path.request_key("a/b", "row-1", SHA), pickup_path.request_key("a_b", "row-1", SHA))      # only the slash differs
        self.assertNotEqual(pickup_path.request_key("x" * 200 + "/1", "row-1", SHA), pickup_path.request_key("x" * 200 + "/2", "row-1", SHA))      # cut, hash keeps them apart

    def test_the_order_passes_the_valid_key_to_the_client(self):
        seen = []
        pickup_path.order_ref(lambda op, payload, key, repo=None: seen.append((key, repo, payload["ref"])) or {"status": "done"}, "row-2115", SHA, BIFROST)
        self.assertEqual(len(seen), 1)
        self.assertTrue(dume_accepts(seen[0][0]), seen[0][0])
        self.assertEqual(seen[0][1:], (BIFROST, "refs/heads/row-2115"))      # repo and ref are not changed, only the key


if __name__ == "__main__":
    unittest.main()
