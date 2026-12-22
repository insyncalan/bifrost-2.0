"""Follow-up of row 2404 (no row number yet; Jarvis WO-M74078/81, 22-12 04:36-04:37): after #1420 the exit facts run still printed "the row's head X is not the READY_FOR_QA head Y, nothing moved" for rows 2390 and 2398.
Live facts (kv + feed-runs.jsonl): row 2390 pr 1407 (int), the only ticketed READY_FOR_QA is for PR 1404 (the closed predecessor), the events of PR 1407 carry ticket null. Row 2398 pr 1413: the latest ticketed event is PR 1415 (head 96f89bfc), the PR 1413 event with ticket 2398 and the row head is older.
The run log read keeps ONE event per ticket (the latest), so the event of the row's own PR is lost. Now the signal comes from the event of the ROW's PR: the ticket's latest event when it is for the row's PR, else the latest event of the row's PR (by_pr) when its ticket is null or the row's own.
Fakes only: no KV, no feed, no network."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import exit_tick  # noqa: E402
import exit_tick_kv  # noqa: E402
sys.path.insert(0, HERE)
from test_defect_2180 import FakeKV, ready  # noqa: E402

H1404, H1407, H1413, H1415 = ("9f3e55ca" + "0" * 32, "9f764a21" + "1" * 32, "0c778a94" + "2" * 32, "96f89bfc" + "3" * 32)


def kv(t, pr, head, extra=None):
    return FakeKV({t: dict({"stage": 2, "stage_numbering": 2, "pr": pr, "gh_state": {"pr": pr, "head_sha": head}}, **(extra or {}))})


def kvt(kvl, events, by_pr=None):
    """kv_tickets with the events as the run log read gives them: the per-ticket map carrying .by_pr"""
    ev = exit_tick.EventsByPr(events)
    ev.by_pr = by_pr
    return exit_tick_kv.kv_tickets(kvl, ev)


class RowPr(unittest.TestCase):
    def test_row_2398_uses_its_own_prs_ticketed_event_not_the_later_pr(self):      # AP1
        events = {"2398": ready(H1415, pr=1415, t="2398")}
        by_pr = {1413: ready(H1413, pr=1413, t="2398"), 1415: ready(H1415, pr=1415, t="2398")}
        tickets, _, lines = kvt(kv("2398", 1413, H1413), events, by_pr)
        self.assertEqual(tickets["2398"]["ready_for_qa"]["head"], H1413)
        self.assertEqual((tickets["2398"]["ready_for_qa"]["pr"], tickets["2398"]["ready_for_qa"]["ticket"], lines), (1413, "2398", []))

    def test_row_2390_takes_the_ticketless_event_of_its_pr(self):      # AP2
        events = {"2390": ready(H1404, pr=1404, t="2390")}
        by_pr = {1404: ready(H1404, pr=1404, t="2390"), 1407: ready(H1407, pr=1407, t=None)}
        tickets, _, lines = kvt(kv("2390", 1407, H1407), events, by_pr)
        self.assertEqual((tickets["2390"]["ready_for_qa"]["head"], tickets["2390"]["ready_for_qa"]["pr"], tickets["2390"]["ready_for_qa"]["ticket"], lines), (H1407, 1407, "2390", []))

    def test_row_2390_with_no_ticketed_event_at_all_is_driven_from_the_row_pr(self):      # AP2b: no entry under the ticket: the row's PR event stands in
        tickets, _, lines = kvt(kv("2390", 1407, H1407), {}, {1407: ready(H1407, pr=1407, t=None)})
        self.assertEqual((tickets["2390"]["ready_for_qa"]["head"], lines), (H1407, []))

    def test_an_event_of_another_ticket_or_pr_is_never_borrowed(self):      # AP3
        refused = "NOT CHECKED: ticket 2390: the row's head %s is not the READY_FOR_QA head %s, nothing moved" % (H1407[:8], H1404[:8])
        events = {"2390": ready(H1404, pr=1404, t="2390")}
        for by_pr in ({1407: ready(H1407, pr=1407, t="2399")}, {1408: ready(H1407, pr=1408, t=None)}, {}, None):
            tickets, _, lines = kvt(kv("2390", 1407, H1407), events, by_pr)
            self.assertIsNone(tickets["2390"]["ready_for_qa"], by_pr)
            self.assertEqual(lines, [refused], by_pr)

    def test_the_tickets_own_event_for_the_row_pr_is_not_replaced(self):      # AP4: row 2404's path is as built
        events = {"1": ready("a" * 40, pr=7)}
        by_pr = {7: ready("b" * 40, pr=7)}
        tickets, _, lines = kvt(kv("1", 7, "c" * 40), events, by_pr)
        self.assertEqual((tickets["1"]["ready_for_qa"]["head"], lines), ("c" * 40, []))
        tickets, _, lines = kvt(kv("1", 7, "a" * 40), events, by_pr)
        self.assertEqual((tickets["1"]["ready_for_qa"]["head"], lines), ("a" * 40, []))

    def test_the_run_log_gives_the_latest_event_per_pr_ticketless_too(self):      # AP5
        evs = [ready(H1407, pr=1407, t=None), ready(H1404, pr=1404, t="2390"), dict(ready(H1413, pr=1413, t=None), time="t1"), ready(H1413, pr=1413, t="2398")]
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "feed-runs.jsonl")
            with open(p, "w") as fh:
                fh.write(json.dumps({"trigger_log": evs[:2]}) + "\n" + json.dumps({"trigger_log": evs[2:]}) + "\n" + "\n")
            got = exit_tick._runlog_events_by_pr(p)
            self.assertEqual(sorted(got), [1404, 1407, 1413])
            self.assertEqual((got[1413]["ticket"], got[1407]["ticket"], got[1404]["ticket"]), ("2398", None, "2390"))
            self.assertEqual(sorted(exit_tick._runlog_events(p)), ["2390", "2398"])      # the per-ticket read is as before
            self.assertEqual(exit_tick._runlog_events(p).by_pr, got)      # and it carries the per-PR read, so no caller changes its call


if __name__ == "__main__":
    unittest.main()
