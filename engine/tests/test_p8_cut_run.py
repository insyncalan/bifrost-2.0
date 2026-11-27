"""P8 slice 2: the cut run in engine/release/cut_run.py (tag, Mac zip, draft, asset check, publish), the done_check at merge, the Released check per row.
One test per item; steps are stubs that record the call (no GitHub, no git push, no macOS, no real publish). The rows go through the real decider.
Run: cd engine && python3 -m unittest tests.test_p8_cut_run"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT))
import cut_run  # noqa: E402
from bifrost import decider  # noqa: E402

S = "a" * 40
PLAN = {"cut": True, "sha": S, "tag": "v1.4.0", "mac_ticket": None, "released": ["r1"], "stays_5": []}
S5 = {"state": "5", "work": "active", "done_check_failed": False}


class Steps:
    """Records the order of calls; `fail` names the step that fails or raises."""
    def __init__(self, check_exit=0, mac="clark-1.4.0-mac.zip", boom=None):
        self.calls, self.check_exit, self.mac, self.boom = [], check_exit, mac, boom

    def _do(self, name, *a):
        self.calls.append((name,) + a)
        if self.boom == name:
            raise RuntimeError(name + " broke")

    def tag(self, sha, tag): self._do("tag", sha, tag)
    def mac_zip(self, tag):
        self._do("mac_zip", tag)
        return self.mac
    def draft(self, tag, assets): self._do("draft", tag, tuple(assets))
    def check_assets(self, tag):
        self._do("check_assets", tag)
        return self.check_exit
    def publish(self, tag, prerelease=False): self._do("publish", tag, prerelease)


class Cut(unittest.TestCase):
    def names(self, steps):
        return [c[0] for c in steps.calls]

    def test_1_the_steps_run_in_order_and_publish_is_a_full_release(self):
        st = Steps()
        got = cut_run.run_cut(PLAN, st)
        self.assertEqual(self.names(st), ["tag", "mac_zip", "draft", "check_assets", "publish"])
        self.assertEqual(st.calls[0], ("tag", S, "v1.4.0"))
        self.assertEqual(st.calls[-1], ("publish", "v1.4.0", False))          # never a pre-release
        self.assertTrue(got["published"])
        self.assertEqual([x["result"] for x in got["log"]], ["pass"] * 5)

    def test_2_no_cut_in_the_plan_calls_nothing(self):
        st = Steps()
        got = cut_run.run_cut({"cut": False, "reason": "4 user-visible"}, st)
        self.assertEqual((st.calls, got["published"]), ([], False))

    def test_3_a_failed_asset_check_leaves_the_draft_and_never_publishes(self):
        st = Steps(check_exit=1)
        got = cut_run.run_cut(PLAN, st)
        self.assertNotIn("publish", self.names(st))
        self.assertEqual((got["published"], got["log"][-1]["step"], got["log"][-1]["result"]), (False, "check_assets", "fail"))

    def test_4_a_mac_zip_that_was_not_built_never_blocks_and_the_ticket_is_carried(self):
        ticket = {"release": "Tech Debt - Priority", "ledger_release": "none", "title": "Mac zip not built for v1.4.0: not run"}
        st = Steps(mac=None)
        got = cut_run.run_cut(dict(PLAN, mac_ticket=ticket), st)
        self.assertEqual((got["published"], st.calls[2]), (True, ("draft", "v1.4.0", ())))     # draft with no Mac asset
        self.assertEqual(got["mac_ticket"], ticket)
        self.assertIn(("mac_zip", "not run"), [(x["step"], x["result"]) for x in got["log"]])
        boom = Steps(boom="mac_zip")                                                           # a Mac step that raises is also "not run", not a stop
        self.assertTrue(cut_run.run_cut(PLAN, boom)["published"])

    def test_5_a_step_that_raises_stops_the_run_as_not_checked_and_publish_never_comes(self):
        for step in ("tag", "draft", "check_assets"):
            st = Steps(boom=step)
            got = cut_run.run_cut(PLAN, st)
            self.assertNotIn("publish", self.names(st), step)
            self.assertEqual((got["published"], got["log"][-1]["step"], got["log"][-1]["result"]), (False, step, "not checked"), step)


    def test_5b_an_asset_check_answer_that_is_not_an_int_exit_code_never_publishes(self):
        for bad in (False, None, True, "0"):
            st = Steps(check_exit=bad)
            got = cut_run.run_cut(PLAN, st)
            self.assertNotIn("publish", self.names(st), repr(bad))
            self.assertEqual((got["published"], got["log"][-1]["step"], got["log"][-1]["result"]), (False, "check_assets", "not checked"), repr(bad))


class Rows(unittest.TestCase):
    def test_6b_a_done_check_answer_that_is_not_an_int_exit_code_is_not_checked_with_no_event(self):
        for bad in (False, None, True, "1"):
            got = cut_run.merge_done_check("1712", S, lambda sha, b=bad: b)
            self.assertEqual((got["result"], got["event"]), ("not checked", None), repr(bad))

    def test_6_done_check_at_merge_fails_the_row_by_the_decider_and_not_checked_is_never_a_pass(self):
        ev = cut_run.merge_done_check("1712", S, lambda sha: 1)
        self.assertEqual(ev["event"]["type"], "MERGE_DONE_CHECK_FAILED")
        got = decider.decide(S5, ev["event"])
        self.assertEqual((got["state"]["state"], got["state"]["done_check_failed"]), ("5", True))
        self.assertEqual(cut_run.merge_done_check("1712", S, lambda sha: 0), {"result": "pass", "event": None})
        nc = cut_run.merge_done_check("1712", S, lambda sha: 3)
        self.assertEqual((nc["result"], nc["event"]), ("not checked", None))

    def test_7_released_check_per_row_by_ancestry_and_a_failed_done_check_is_released_with_a_p0_ticket(self):
        rows = [{"ticket": "1", "merge_sha": "m1"}, {"ticket": "2", "merge_sha": "m2"}]
        evs = cut_run.release_events(rows, S, lambda m, tag_sha: m == "m1")
        self.assertEqual([(e["type"], e["ticket"]) for e in evs], [("RELEASE_CHECK_PASSED", "1"), ("RELEASE_CHECK_FAILED", "2")])
        self.assertEqual(decider.decide(S5, evs[0])["state"]["state"], "6")
        bad = decider.decide(dict(S5, done_check_failed=True), evs[0])
        self.assertEqual((bad["state"]["state"], bad["row"]), ("6", "T32"))                   # Released, done-check failed + P0 fix ticket
        self.assertEqual(decider.decide(S5, evs[1])["state"]["state"], "5")                    # not in the tag: stays Merged, listed


if __name__ == "__main__":
    unittest.main()
