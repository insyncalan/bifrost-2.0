"""P7 slice 3: the conflict source. A queued PR that no longer merges cleanly (GitHub: mergeable_state dirty) is a collector fact MERGE_CONFLICT,
and the merge path turns it into MERGE_FAILED reason conflict (-> Rework). Fixtures only; no live Mergify. Run: cd engine && python3 -m unittest tests.test_p7_slice3"""
import unittest

from bifrost import merge_path
from bifrost.collector import Collector, rest_pr_item

H = "b" * 40


def pr(state="dirty", labels=("queue",), open_=True, **more):
    p = {"number": 2500, "title": "Row 1712 fix", "state": "open" if open_ else "closed", "merged": False, "mergeable_state": state, "updated_at": "2026-11-27T02:00:00Z",
         "head": {"sha": H, "ref": "team-cap-1712-27-11"}, "labels": [{"name": n} for n in labels], "html_url": "https://example.invalid/pr/2500", "user": {"login": "cap"}}
    p.update(more)
    return p


class Conflict(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.c = Collector(self.out.append)

    def test_1_a_queued_open_pr_that_is_dirty_is_one_merge_conflict_per_head(self):
        self.c.ingest(rest_pr_item(pr()))
        self.c.ingest(rest_pr_item(pr()))                                   # the next hourly read of the same PR: still one fact
        self.assertEqual([(e["name"], e["ticket"], e["head_sha"], e["result"]) for e in self.out], [("MERGE_CONFLICT", "1712", H, "fail")])
        self.assertEqual(self.out[0]["event_id"], "github:pr:2500:conflict:" + H)

    def test_2_no_conflict_fact_for_a_clean_unknown_unlabelled_or_closed_pr(self):
        for p in (pr("clean"), pr("unknown"), pr(labels=("v1.4",)), pr(open_=False)):
            self.c.ingest(rest_pr_item(p))
        self.assertEqual(self.out, [])

    def test_3_the_merge_path_turns_it_into_merge_failed_conflict(self):
        self.c.ingest(rest_pr_item(pr()))
        self.assertEqual(merge_path.engine_events(self.out), [merge_path.merge_failed(H, "conflict", "1712")])


if __name__ == "__main__":
    unittest.main()
