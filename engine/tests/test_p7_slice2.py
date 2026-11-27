"""P7 slice 2: the engine orders the `queue` label, the Rework submit needs the three proofs, a fix is read as its own diff only, a feature change holds the row.
One test per item. Pure functions plus the real decider. No GitHub, no Mergify (the live parts are P9a and Dum-E's).
Run: cd engine && python3 -m unittest tests.test_p7_slice2"""
import unittest
from datetime import datetime, timedelta, timezone

from bifrost import decider, merge_path, rework

H, H2 = "b" * 40, "c" * 40
S4 = {"state": "4", "work": "active", "done_check_failed": False}
S4R = {"state": "4R", "work": "active", "done_check_failed": False}
DUBAI = timezone(timedelta(hours=4))


class Slice2(unittest.TestCase):
    def test_1_a_ticket_in_ready_to_merge_gets_one_queue_order_per_head(self):
        o = merge_path.queue_order("1712", 7, H, S4, held=set())
        self.assertEqual((o["kind"], o["ticket"], o["pr"], o["head_sha"], o["label"]), ("QUEUE_LABEL", "1712", 7, H, "queue"))
        self.assertIsNone(merge_path.queue_order("1712", 7, H, S4, held={o["key"]}))                    # the same head again: no second order
        self.assertEqual(merge_path.queue_order("1712", 7, H2, S4, held={o["key"]})["head_sha"], H2)    # a fixed head is queued again
        for st in (dict(S4, work="hold"), S4R, {"state": "3", "work": "active", "done_check_failed": False}):
            self.assertIsNone(merge_path.queue_order("1712", 7, H, st, held=set()))                     # only stage 4, never on hold

    def test_2_a_rework_submit_passes_only_with_all_three_proofs_and_the_decider_takes_it(self):
        ok = rework.submit("1712", failed_head=H, fixed_head=H2, pr_files=["a.py"], fix_files=["a.py"], honesty_ok=True, named_tests_ok=True, read_head=H2)
        self.assertEqual((ok["type"], ok["result"], ok["reasons"]), ("REWORK_SUBMITTED", "pass", []))
        self.assertEqual(decider.decide(S4R, ok)["state"]["state"], "4")                                # T22: back to the queue
        bad = {"honesty_ok": False}, {"named_tests_ok": False}, {"read_head": H}, {"read_head": None}, {"fix_files": ["new.py"]}, {"fixed_head": H, "read_head": H}
        for change in bad:
            kw = dict(failed_head=H, fixed_head=H2, pr_files=["a.py"], fix_files=["a.py"], honesty_ok=True, named_tests_ok=True, read_head=H2)
            kw.update(change)
            got = rework.submit("1712", **kw)
            self.assertEqual((got["result"], bool(got["reasons"])), ("fail", True), change)
            self.assertEqual(decider.decide(S4R, got)["state"]["state"], "4R", change)                  # T21: stays in Rework

    def test_2b_a_head_that_is_not_a_full_sha_never_passes(self):
        kw = dict(failed_head=H, pr_files=["a.py"], fix_files=["a.py"], honesty_ok=True, named_tests_ok=True)
        for fixed, read in ((None, None), ("zz", "zz"), (H2[:8], H2[:8]), (H2 + "\n", H2 + "\n")):
            got = rework.submit("1712", fixed_head=fixed, read_head=read, **kw)
            self.assertEqual(got["result"], "fail", (fixed, read))
            self.assertIn("head is not a full sha", " ".join(got["reasons"]))
            self.assertEqual(decider.decide(S4R, got)["state"]["state"], "4R")
        self.assertIsNone(rework.fix_read_order("1712", 7, failed_head=H, fixed_head=None, fix_files=["a.py"]))
        self.assertIsNone(rework.fix_read_order("1712", 7, failed_head=H, fixed_head="zz", fix_files=["a.py"]))

    def test_2c_a_bad_hold_row_does_not_hide_the_over_limit_alert(self):
        rows = [{"ticket": str(i), "work": "active"} for i in range(5)] + [{"ticket": "9", "work": "hold", "hold_since": "2026-11-27T04:00:00"}]
        got = rework.alerts(rows, datetime(2026, 11, 28, tzinfo=DUBAI))
        self.assertEqual([a["event"] for a in got], ["REWORK_QUEUE_OVER_LIMIT", "HOLD_TIME_NOT_CHECKED"])

    def test_3_the_reader_gets_only_the_fix_diff_not_the_whole_pr(self):
        o = rework.fix_read_order("1712", 7, failed_head=H, fixed_head=H2, fix_files=["a.py"])
        self.assertEqual((o["kind"], o["diff"], o["files"], o["whole_pr"]), ("READ_FIX_DIFF", "%s..%s" % (H, H2), ["a.py"], False))
        self.assertIsNone(rework.fix_read_order("1712", 7, failed_head=H, fixed_head=H, fix_files=["a.py"]))   # no new commit: nothing to read

    def test_4_a_feature_change_holds_the_row_and_wanda_is_told_then_the_24h_clock_runs(self):
        ev, alert = rework.feature_change_needed("1712", H, "needs a new setting")
        self.assertEqual((ev["type"], alert["to"], alert["event"]), ("FEATURE_CHANGE_NEEDED", ["Wanda", "Alan"], "FEATURE_CHANGE_NEEDED"))
        held = decider.decide(S4R, ev)["state"]
        self.assertEqual((held["state"], held["work"]), ("4R", "hold"))                                  # T23
        t0 = datetime(2026, 11, 27, 4, 0, tzinfo=DUBAI)
        rows = [{"ticket": "1712", "work": "hold", "hold_since": t0.isoformat()}]
        self.assertEqual(rework.alerts(rows, t0 + timedelta(hours=23)), [])
        self.assertEqual(rework.alerts(rows, t0 + timedelta(hours=25))[0]["event"], "DECISION_WAITING_24H")
        for route, want in (("build_lead", "2"), ("other_route", "0")):                                   # T24, T25: only Wanda or Alan decide
            dec = {"type": "DECISION_RECORDED", "route": route, "actor": "Wanda"}
            self.assertEqual(decider.decide(held, dec)["state"]["state"], want)
        self.assertFalse(decider.decide(held, {"type": "DECISION_RECORDED", "route": "build_lead", "actor": "Thor"})["ok"])

    def test_5_a_hold_since_without_an_offset_is_not_checked_and_says_so(self):
        got = rework.alerts([{"ticket": "1712", "work": "hold", "hold_since": "2026-11-27T04:00:00"}], datetime(2026, 11, 28, tzinfo=DUBAI))
        self.assertEqual((got[0]["event"], got[0]["ticket"], got[0]["to"]), ("HOLD_TIME_NOT_CHECKED", "1712", ["Jarvis"]))
        self.assertIn("offset", got[0]["why"])


if __name__ == "__main__":
    unittest.main()
