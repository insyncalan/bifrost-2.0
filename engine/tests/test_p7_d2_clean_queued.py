"""P7 D2, a clean queued PR: the Dum-E pr.get detail of a PR that can merge (mergeable True, state clean) maps to "clean", not "unknown", so the hourly step gives no
NOT CHECKED line for it after the 3 hour threshold. A state that really is unknown still gives the line; dirty and the other states map as before. Fixtures only.
Run: cd engine && python3 -m unittest tests.test_p7_d2_clean_queued"""
import unittest

from bifrost import collector, live_reads
from bifrost.collector import EtagPoller
from tests.test_p7_d2_dume_wire import Dume, detail, step, H
from tests.test_p9b_live_reads import Net, QUEUED


def mapped(**kw):
    return collector.dume_pr_item(detail(**kw))["payload"]["pull_request"]["mergeable_state"]


class CleanQueued(unittest.TestCase):
    def test_1_a_clean_detail_maps_to_clean(self):
        self.assertEqual(mapped(mergeable=True, mergeable_state="clean"), "clean")

    def test_2_a_clean_queued_pr_four_hours_on_gives_no_line_and_no_item(self):
        d = Dume({2500: [detail(mergeable=True, mergeable_state="clean")] * 5})
        st, out = {}, []
        for hour in (10, 11, 12, 13, 14):
            out.append(step(d, hour, st))
        self.assertEqual(out[4], {"items": [], "lines": []})
        self.assertEqual(out, [{"items": [], "lines": []}] * 5)
        self.assertEqual(st, {})

    def test_3_a_state_that_really_is_unknown_or_blank_after_three_hours_gives_the_line(self):
        for kw in ({"mergeable": None, "mergeable_state": "unknown"}, {"mergeable": None, "mergeable_state": None}):
            d = Dume({2500: [detail(**kw)] * 5})
            st, out = {}, []
            for hour in (10, 11, 12, 13, 14):
                out.append(step(d, hour, st))
            self.assertEqual([len(o["lines"]) for o in out], [0, 0, 0, 1, 1], kw)
            self.assertEqual(out[4], {"items": [], "lines": [{"key": "not-checked:mergeable:2500:%s" % H,
                             "line": "NOT CHECKED: mergeable_state of PR 2500 still unknown after 4 hours, no conflict check"}]}, kw)

    def test_4_the_other_states_map_as_before(self):
        self.assertEqual(mapped(mergeable=False, mergeable_state="dirty"), "dirty")
        self.assertEqual(mapped(mergeable=False, mergeable_state=None), "dirty")
        for kw in ({"mergeable": True, "mergeable_state": "dirty"}, {"mergeable": False, "mergeable_state": "clean"}, {"mergeable": None, "mergeable_state": "clean"},
                   {"mergeable": True, "mergeable_state": "blocked"}, {"mergeable": True, "mergeable_state": "behind"}, {"mergeable": True, "mergeable_state": "unstable"},
                   {"mergeable": True, "mergeable_state": "has_hooks"}, {"mergeable": True, "mergeable_state": "draft"}, {"mergeable": True, "mergeable_state": None},
                   {"mergeable": True, "mergeable_state": "clean", "head_sha": "xyz"}, {"mergeable": True, "mergeable_state": "clean", "labels": "queue"}):
            self.assertEqual(mapped(**kw), "unknown", kw)

    def test_5_a_clean_read_after_unknown_clears_the_wait(self):
        d = Dume({2500: [detail(mergeable=None, mergeable_state="unknown")] * 2 + [detail(mergeable=True, mergeable_state="clean")] * 3})
        st, out = {}, []
        for hour in (10, 11, 12, 13, 14):
            out.append(step(d, hour, st))
        self.assertEqual([len(o["lines"]) for o in out], [0] * 5)
        self.assertEqual(st, {})

    def test_6_the_rest_read_of_a_clean_pr_is_unchanged(self):
        from tests.test_p9b_live_reads import pull
        net = Net({"/repos/o/r/pulls/2500": [(200, "e", pull("clean"))] + [(304, None, None)] * 4})
        st, p = {}, EtagPoller(net)
        got = [live_reads.mergeable_items(p, "o/r", QUEUED, h, st) for h in (10, 11, 12, 13, 14)]
        self.assertEqual(got, [{"items": [], "lines": []}] * 5)


if __name__ == "__main__":
    unittest.main()
