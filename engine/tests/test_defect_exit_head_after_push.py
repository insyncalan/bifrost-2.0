"""Row 2404 (Bifrost Defect): the exit tick refused a stage 2 row whose PR was pushed again after READY_FOR_QA (rows 2390 and 2400): the row head differed from the READY_FOR_QA event head, so nothing moved for good.
Now, when the event and the row name the SAME PR and the row head is a 40-hex sha, the signal head is the ROW head. Another PR, no PR on the row, or an unreadable row head stay NOT CHECKED with the old text; the exit check still wants every fact on the head it checks.
Fakes only: no KV, no feed, no network."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import exit_tick  # noqa: E402
import exit_tick_kv  # noqa: E402
sys.path.insert(0, HERE)
from test_defect_2180 import FakeKV, ready  # noqa: E402

OLD, NEW = "9f3e55ca" + "0" * 32, "9f764a21" + "1" * 32


def kv(row_head=NEW, pr=7, t="1"):
    gs = {"head_sha": row_head}
    row = {"stage": 2, "stage_numbering": 2, "gh_state": gs}
    if pr is not None:
        row["pr"] = pr
    return FakeKV({t: row})


class HeadAfterPush(unittest.TestCase):
    def test_a_push_after_ready_is_checked_on_the_row_head(self):      # AP1
        tickets, _, lines = exit_tick_kv.kv_tickets(kv(), {"1": ready(OLD, pr=7)})
        self.assertEqual(tickets["1"]["ready_for_qa"]["head"], NEW)
        self.assertEqual(tickets["1"]["ready_for_qa"]["pr"], 7)
        self.assertEqual(lines, [])

    def test_another_pr_is_still_not_checked(self):      # AP2
        for pr in (8, None):
            tickets, _, lines = exit_tick_kv.kv_tickets(kv(pr=pr), {"1": ready(OLD, pr=7)})
            self.assertIsNone(tickets["1"]["ready_for_qa"], pr)
            self.assertEqual(lines, ["NOT CHECKED: ticket 1: the row's head %s is not the READY_FOR_QA head %s, nothing moved" % (NEW[:8], OLD[:8])], pr)

    def test_an_unreadable_row_head_is_still_not_checked(self):      # AP3
        for h in ("9f764a21", None, "A" * 40, 7):
            tickets, _, lines = exit_tick_kv.kv_tickets(kv(row_head=h), {"1": ready(OLD, pr=7)})
            self.assertIsNone(tickets["1"]["ready_for_qa"], h)
            self.assertEqual(lines, ["NOT CHECKED: ticket 1: the row has no readable head (gh_state.head_sha), nothing moved"], h)

    def test_reads_on_the_old_head_do_not_pass(self):      # AP4: the facts of the old head under the row head's name: result fail, one job row, 0 writes
        tickets, _, _ = exit_tick_kv.kv_tickets(kv(), {"1": ready(OLD, pr=7)})
        stale = {"ticket": "1", "head": NEW, "ready_for_qa": {"head": NEW, "pr": 7, "ticket": "1"},
                 "pre_ci": {"head": OLD, "result": "pass"}, "scan": {"head": OLD, "result": "clean"}}
        tickets["1"]["builder"] = "cap"
        rep = exit_tick.drive(tickets, lambda t: stale)
        self.assertEqual([e["event"]["result"] for e in rep["events"]], ["fail"], rep)
        self.assertEqual((len(rep["jobs"]), rep["writes"]), (1, 0), rep)

    def test_the_logged_rows_2390_and_2400_are_not_refused(self):      # AP5: the two live lines as the log holds them
        rows = {"2390": {"stage": 2, "stage_numbering": 2, "pr": 1407, "gh_state": {"head_sha": "9f764a21" + "a" * 32}},
                "2400": {"stage": 2, "stage_numbering": 2, "pr": 1416, "gh_state": {"head_sha": "4f6ea15e" + "b" * 32}}}
        events = {"2390": ready("9f3e55ca" + "c" * 32, pr=1407, t="2390"), "2400": ready("324a4feb" + "d" * 32, pr=1416, t="2400")}
        tickets, _, lines = exit_tick_kv.kv_tickets(FakeKV(rows), events)
        self.assertEqual([x for x in lines if "is not the READY_FOR_QA head" in x], [])
        self.assertEqual({t: tickets[t]["ready_for_qa"]["head"][:8] for t in rows}, {"2390": "9f764a21", "2400": "4f6ea15e"})


if __name__ == "__main__":
    unittest.main()
