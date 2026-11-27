"""P7 D1: a green PR merged by Mergify is MERGED with its merge sha, outside_pipeline false, when the merge commit's tree is the tree of the merge-queue draft that "Tests passed" passed on.
The draft's head, tree and conclusion arrive in MERGE_FACTS.queue (the check events carry no tree). Real values: clark#2507 and clark#2515 (done.json D1 checked, 27-11-2026).
Run: cd engine && python3 -m unittest tests.test_p7_d1_tree"""
import unittest

from bifrost import merge_path
from bifrost.collector import Collector

REAL = {      # pr: (merge commit, its tree, draft PR, draft head, draft tree)
    "2507": ("3c797b05f32c7c3c7d83bc17eddf58d6f0bc548a", "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4", 2510, "cdaca924bdfee0f704b9bc0fe0680f66c2eb390c", "95fa41b53b95fad9cb1148f71d3a6f43bfbf08a4"),
    "2515": ("d7648cf079a957ca855059f7174f4d2deffa1a8c", "334c4f9bb453575174833b12482e80d38cde7c86", 2518, "0e3ea8027ca1ab60f708b33f5ab2685792160354", "334c4f9bb453575174833b12482e80d38cde7c86"),
}
OTHER_TREE, OTHER_HEAD = "e" * 40, "f" * 40


def facts(t, tree=None, head=None, conclusion="success"):
    mc, mtree, dpr, dhead, dtree = REAL[t]
    return {"name": "MERGE_FACTS", "ticket": t, "head_sha": "a" * 40, "evidence": mc, "tree": mtree, "files": ["x.py"],
            "queue": {"pr": dpr, "head_sha": head or dhead, "head_ref": "mergify/merge-queue/x", "tree": tree or dtree, "conclusion": conclusion, "run_url": None, "run_id": 1}}


def passed(t, result="pass", head=None):
    return {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": result, "head_sha": head or REAL[t][3], "ticket": t}      # no tree: the real check events carry none


def merged(t, **over):
    mc, mtree = REAL[t][:2]
    return dict({"name": "MERGED", "ticket": t, "head_sha": "a" * 40, "evidence": mc, "tree": mtree, "actor": "mergify[bot]"}, **over)


def final(events):
    return [e for e in merge_path.engine_events(events) if e["type"] == "MERGED"][0]


def flags(e):
    return (e["outside_pipeline"], e["sha_mismatch"], e["tested_sha"])


class D1(unittest.TestCase):
    def test_real_prs_facts_then_green_then_merged_is_merged_inside_the_pipeline(self):
        for t, (mc, _, _, dhead, _) in REAL.items():
            for order in ((facts(t), passed(t), merged(t)), (passed(t), facts(t), merged(t)), (passed(t), merged(t), facts(t))):      # the facts line may come after the merge
                e = final(list(order))
                self.assertEqual((e["merge_sha"], flags(e)), (mc, (False, False, dhead)), t)

    def test_hostile_the_merge_tree_is_not_a_draft_tree(self):
        t = "2507"
        for name, evs in (("tree of a different draft", [facts(t, tree=OTHER_TREE), passed(t), merged(t)]),
                          ("merged tree empty", [facts(t), passed(t), merged(t, tree="")]),
                          ("merged tree missing", [facts(t), passed(t), {k: v for k, v in merged(t).items() if k != "tree"}]),
                          ("draft tree empty", [facts(t, tree=" "), passed(t), merged(t)]),
                          ("merged tree of the other real PR", [facts(t), passed(t), merged(t, tree=REAL["2515"][1])])):
            self.assertEqual(flags(final(evs)), (True, True, None), name)

    def test_hostile_the_draft_did_not_pass(self):
        t = "2507"
        for name, evs in (("draft failed", [facts(t), passed(t, "fail"), merged(t)]),
                          ("pass then fail", [facts(t), passed(t), passed(t, "fail"), merged(t)]),
                          ("no CI result at all", [facts(t), merged(t)]),
                          ("queue says failure", [facts(t, conclusion="failure"), passed(t), merged(t)]),
                          ("pass is on another head than the draft", [facts(t), passed(t, head=OTHER_HEAD), merged(t)]),
                          ("facts name another draft head than the pass", [facts(t, head=OTHER_HEAD), passed(t), merged(t)])):
            self.assertEqual(flags(final(evs)), (True, True, None), name)

    def test_the_two_real_prs_do_not_vouch_for_each_other(self):
        e = final([facts("2507"), passed("2507"), facts("2515"), merged("2515")])      # 2515's draft never passed
        self.assertEqual(flags(e), (True, True, None))

    def test_through_the_real_collector(self):
        t = "2507"
        mc, mtree, dpr, dhead, dtree = REAL[t]
        chk = {"event": "check_run", "payload": {"sender": {"login": "mergify[bot]"}, "check_run": {
            "status": "completed", "head_sha": dhead, "name": "Tests passed", "id": 140414510208, "completed_at": "2026-11-27T09:10:00Z", "conclusion": "success",
            "app": {"slug": "mergify"}, "pull_requests": [{"number": dpr}], "check_suite": {"head_branch": "mergify/merge-queue/x"}}}}
        pr = {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "mergify[bot]"}, "pull_request": {
            "number": 2507, "merged": True, "merge_commit_sha": mc, "merged_at": "2026-11-27T09:14:52Z", "merged_by": {"login": "mergify[bot]"},
            "head": {"sha": "a" * 40, "ref": "row-9"}, "title": "Row 9", "updated_at": "2026-11-27T09:14:52Z",
            "merge_facts": {"tree": mtree, "files": ["x.py"], "queue": {"pr": dpr, "head_sha": dhead, "head_ref": "mergify/merge-queue/x", "tree": dtree, "conclusion": "success"}}}}}
        out = []
        c = Collector(out.append, merge_facts=True)
        c.ingest(chk)
        c.ingest(pr)
        e = final(out)
        self.assertEqual((e["merge_sha"], flags(e)), (mc, (False, False, dhead)))


if __name__ == "__main__":
    unittest.main()
