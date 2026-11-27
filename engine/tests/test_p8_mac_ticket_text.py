"""P8 #173: the Mac ticket of a release cut says what the run did. Seen in the tower rehearsal-4: the log said mac_zip pass and published false, but the
result carried "Release X was published without clark-X-mac.zip: the Mac runner was off" (the plan's text from the snapshot taken BEFORE the run, copied unchanged).
Rules: no ticket when the zip step passed or never ran; a ticket when the zip step is "not run"; its text says published yes or no as the run did.
LIMIT: stub steps and a fake gateway request only; no GitHub, no real publish.
Run: cd engine && python3 -m unittest tests.test_p8_mac_ticket_text"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "release"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import cut_run  # noqa: E402
import cut_plan  # noqa: E402
import test_p8_cut_run as base  # noqa: E402
import test_p8_cut_live as live  # noqa: E402

TAG = "v1.4.0"
PLAN_TICKET = cut_plan.mac_ticket({"runner": "off", "build": "not_run"}, TAG)       # what the snapshot before the run says
PLAN = dict(base.PLAN, mac_ticket=PLAN_TICKET)


class Run(unittest.TestCase):
    def test_a_zip_that_passed_and_nothing_published_gives_no_ticket(self):
        got = cut_run.run_cut(PLAN, base.Steps(check_exit=1))
        self.assertEqual(([e["result"] for e in got["log"] if e["step"] == "mac_zip"], got["published"]), (["pass"], False))
        self.assertIsNone(got["mac_ticket"])

    def test_a_zip_that_passed_and_was_published_gives_no_ticket(self):
        got = cut_run.run_cut(PLAN, base.Steps())
        self.assertTrue(got["published"])
        self.assertIsNone(got["mac_ticket"])

    def test_a_zip_not_built_and_nothing_published_gives_a_ticket_that_says_not_published(self):
        got = cut_run.run_cut(PLAN, base.Steps(mac=None, check_exit=1))
        t = got["mac_ticket"]
        self.assertFalse(got["published"])
        self.assertEqual((t["release"], t["ledger_release"], t["title"]), ("Tech Debt - Priority", "none", "Mac zip not built for v1.4.0: not run"))
        self.assertIn("was not published", t["body"])
        self.assertIn("no Mac zip was built", t["body"])
        self.assertNotIn("was published without", t["body"])
        self.assertIn("clark-1.4.0-mac.zip", t["body"])

    def test_a_zip_not_built_but_published_says_published_without_it_even_when_the_snapshot_had_no_ticket(self):
        got = cut_run.run_cut(base.PLAN, base.Steps(mac=None))          # the snapshot said the Mac was fine, the zip step then built nothing
        self.assertTrue(got["published"])
        self.assertIn("was published without clark-1.4.0-mac.zip", got["mac_ticket"]["body"])
        self.assertEqual(got["mac_ticket"]["title"], "Mac zip not built for v1.4.0: not run")

    def test_a_mac_zip_step_that_raises_is_not_run_and_the_ticket_carries_the_error_text(self):
        for pub_ok in (True, False):
            st = base.Steps(check_exit=0 if pub_ok else 1)
            def boom(tag): raise TimeoutError("mac runner gave no zip in 600 s")
            st.mac_zip = boom
            got = cut_run.run_cut(PLAN, st)
            step = [e for e in got["log"] if e["step"] == "mac_zip"][0]
            self.assertEqual(step["result"], "not run")
            self.assertIn("mac runner gave no zip in 600 s", step["why"])
            t = got["mac_ticket"]
            self.assertIsNotNone(t)
            self.assertIn("mac runner gave no zip in 600 s", t["body"])
            self.assertEqual(got["published"], pub_ok)
            self.assertIn("was published without" if pub_ok else "no Mac zip was built", t["body"])

    def test_a_run_that_stopped_at_the_tag_never_reached_the_zip_step_and_gives_no_ticket(self):
        got = cut_run.run_cut(PLAN, base.Steps(boom="tag"))
        self.assertNotIn("mac_zip", [e["step"] for e in got["log"]])
        self.assertIsNone(got["mac_ticket"])

    def test_no_cut_keeps_the_plans_own_ticket(self):
        got = cut_run.run_cut(dict(PLAN, cut=False, reason="4 user-visible"), base.Steps())
        self.assertEqual(got["mac_ticket"], PLAN_TICKET)


class LiveCut(unittest.TestCase):
    def test_a_rehearsal_style_run_with_the_zip_passed_and_stop_before_publish_has_no_mac_ticket(self):
        e = live.Env(self)
        e.snap["mac"] = {"runner": "off", "build": "not_run"}          # the snapshot before the run says the Mac was off ...
        res = e.run()                                                  # ... the fake gateway still builds the zip
        self.assertEqual((live.steps_of(res)["mac_zip"]["result"], res["published"]), ("pass", False))
        self.assertIsNone(res["mac_ticket"])

    def test_waiting_for_the_zip_gives_a_ticket_that_says_not_published(self):
        e = live.Env(self, mac=False)
        res = e.run(check=lambda tag: (0, "never asked"))
        self.assertFalse(res["published"])
        self.assertIn("was not published", res["mac_ticket"]["body"])


if __name__ == "__main__":
    unittest.main()
