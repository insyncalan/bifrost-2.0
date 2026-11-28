"""P7 D2: the hourly step takes a queued PR's mergeable state from the Dum-E pr.get detail (collector.dume_pr_item) instead of REST, with the SAME results as the REST read.
Opt-in: live_reads.mergeable_items(..., dume_get=f) and hourly.Transport(..., dume_get=f); f(repo, number) -> the flat pr detail (a dict) or raises. Default (None) is the REST read.
Fixtures only, no live call. Run: cd engine && python3 -m unittest tests.test_p7_d2_dume_wire"""
import unittest

from bifrost import hourly, live_reads
from bifrost.collector import EtagPoller
from tests import test_p7_d2_conflict
from tests.test_p9b_live_reads import QUEUED, H, Net, pull


def detail(**kw):
    return test_p7_d2_conflict.detail(**dict({"head_sha": H}, **kw))


class Dume:
    """dume_get(repo, n): answers[n] is a list consumed in order (a dict, None, or an Exception to raise)."""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, repo, n):
        self.calls.append((repo, n))
        a = self.answers[n].pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def step(dume, hour, st, prs=None):
    return live_reads.mergeable_items(EtagPoller(Net({})), "o/r", QUEUED if prs is None else prs, hour, st, dume_get=dume)


def states(got):
    return [i["payload"]["pull_request"]["mergeable_state"] for i in got["items"]]


class DumeSource(unittest.TestCase):
    def test_1_dirty_detail_is_one_item_and_no_rest_call(self):
        net = Net({})
        d = Dume({2500: [detail()]})
        got = live_reads.mergeable_items(EtagPoller(net), "o/r", QUEUED, 10, {}, dume_get=d)
        self.assertEqual((states(got), got["lines"], d.calls, net.calls), (["dirty"], [], [("o/r", 2500)], []))

    def test_2_no_fact_for_unknown_none_closed_merged_malformed_clean(self):
        for kw in ({"mergeable": None, "mergeable_state": "unknown"}, {"mergeable": None}, {"state": "closed"}, {"merged": True, "state": "closed"},
                   {"head_sha": "xyz"}, {"labels": "queue"}, {"mergeable": True, "mergeable_state": "clean"}):
            got = step(Dume({2500: [detail(**kw)]}), 10, {})
            self.assertEqual([e for e in self.facts(got) if e["name"] == "MERGE_CONFLICT"], [], kw)      # a merged PR may give its MERGED fact, never a conflict

    def facts(self, got):
        from bifrost.collector import Collector
        out = []
        c = Collector(out.append)
        for i in got["items"]:
            c.ingest(i)
        return out

    def test_3_a_dirty_detail_gives_exactly_one_merge_conflict_and_two_reads_one_fact(self):
        from bifrost.collector import Collector
        out, c, st = [], None, {}
        c = Collector(out.append)
        d = Dume({2500: [detail(), detail()]})
        for hour in (10, 11):
            for i in step(d, hour, st)["items"]:
                c.ingest(i)
        self.assertEqual([(e["name"], e["head_sha"]) for e in out], [("MERGE_CONFLICT", H)])

    def test_4_unknown_for_three_hours_is_not_checked_never_clean(self):
        d = Dume({2500: [detail(mergeable=None, mergeable_state="unknown")] * 4})
        st, out = {}, []
        for hour in (10, 11, 12, 13):
            out.append(step(d, hour, st))
        self.assertEqual([len(o["lines"]) for o in out], [0, 0, 0, 1])
        self.assertEqual(out[3]["lines"][0]["key"], "not-checked:mergeable:2500:%s" % H)
        self.assertTrue(out[3]["lines"][0]["line"].startswith("NOT CHECKED: mergeable_state of PR 2500 still unknown after 3 hours"))
        self.assertTrue(all(o["items"] == [] for o in out))

    def test_5_unknown_then_dirty_gives_the_fact_and_clears_the_wait(self):
        st = {}
        a = step(Dume({2500: [detail(mergeable=None, mergeable_state="unknown")]}), 10, st)
        self.assertIn(2500, st)
        b = step(Dume({2500: [detail()]}), 11, st)
        self.assertEqual((a["items"], states(b), st), ([], ["dirty"], {}))

    def test_6_a_read_error_or_no_answer_is_a_not_checked_line_not_clean(self):
        for ans in (OSError("down"), None):
            got = step(Dume({2500: [ans]}), 10, {})
            self.assertEqual(got["items"], [])
            self.assertEqual(len(got["lines"]), 1)
            self.assertTrue(got["lines"][0]["line"].startswith("NOT CHECKED: PR 2500 could not be read"), got)
            self.assertEqual(got["lines"][0]["key"], "not-checked:read:2500:10")

    def test_6b_dume_value_error_and_key_error_give_not_checked(self):
        for exc, text in ((ValueError("bad json"), "ValueError: bad json"), (KeyError("sha"), "KeyError: 'sha'")):
            got = step(Dume({2500: [exc]}), 10, {})
            self.assertEqual(got, {"items": [], "lines": [{"key": "not-checked:read:2500:10",
                             "line": "NOT CHECKED: PR 2500 could not be read (%s), no conflict check this hour" % text}]}, exc)

    def test_6c_rest_read_value_error_or_key_error_is_not_checked_as_on_main(self):
        for exc in (ValueError("bad json"), KeyError("sha")):      # EtagPoller.get turns any transport error into NotChecked: same on main
            got = live_reads.mergeable_items(EtagPoller(Net({"/repos/o/r/pulls/2500": [exc]})), "o/r", QUEUED, 10, {})
            self.assertEqual(got, {"items": [], "lines": [{"key": "not-checked:read:2500:10", "line": "NOT CHECKED: PR 2500 could not be read (/repos/o/r/pulls/2500: %s), no conflict check this hour" % type(exc).__name__}]})

    def test_7_only_queued_open_prs_are_read(self):
        d = Dume({2500: [detail()]})
        got = step(d, 10, {}, prs=[pull("dirty", n=7, labels=("v1.4",)), pull("dirty", n=2500)])
        self.assertEqual((d.calls, states(got)), ([("o/r", 2500)], ["dirty"]))

    def test_8_default_is_still_the_rest_read(self):
        net = Net({"/repos/o/r/pulls/2500": [(200, "e", pull("dirty"))]})
        got = live_reads.mergeable_items(EtagPoller(net), "o/r", QUEUED, 10, {})
        self.assertEqual((states(got), len(net.calls)), (["dirty"], 1))


class TransportWire(unittest.TestCase):
    def http(self, method, url, headers, data=None):
        self.paths.append(url.split("api.github.com", 1)[1])
        path = self.paths[-1]
        if "/pulls?state=open" in path:
            return 200, None, [pull("unknown")]
        return 200, None, []

    def conflicts(self, got):
        return [(f["event"]["reason"], f["event"]["pr"], f["event"]["head_sha"]) for f in got if f["event"]["kind"] == "MERGE_FAILED"]

    def run_step(self, **kw):
        self.paths = []
        t = hourly.Transport(self.http, "tok", ["o/r"], "o", 3, {}, **kw)
        return t.github_facts(3600 * 10)

    def test_9_transport_with_dume_get_reads_no_pulls_n_and_gives_one_conflict(self):
        d = Dume({2500: [detail()]})
        got = self.run_step(dume_get=d)
        self.assertEqual(self.conflicts(got), [("conflict", 2500, H)])
        self.assertEqual(d.calls, [("o/r", 2500)])
        self.assertFalse([p for p in self.paths if "/pulls/2500" in p], self.paths)

    def test_10_transport_default_reads_pulls_n_by_rest(self):
        self.paths = []
        def http(method, url, headers, data=None):
            p = url.split("api.github.com", 1)[1]
            self.paths.append(p)
            if "/pulls?state=open" in p:
                return 200, None, [pull("unknown")]
            if p.endswith("/pulls/2500"):
                return 200, "e", pull("dirty")
            return 200, None, []
        got = hourly.Transport(http, "tok", ["o/r"], "o", 3, {}).github_facts(3600 * 10)
        self.assertEqual(self.conflicts(got), [("conflict", 2500, H)])
        self.assertTrue([p for p in self.paths if p.endswith("/pulls/2500")])


if __name__ == "__main__":
    unittest.main()
