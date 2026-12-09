"""Row 2217 gap (done-check NOT-COMPLETE on DoD-2): the MERGE_FAILED record itself. The row's own test asserts the 4 to 4R move and that a repeat moves nothing; it never reads the one request the move sends. That request IS the record: its reason names the run ("MERGE_FAILED run <id>"), its key is the ticket, and the rework_job it sets carries the failed head. Fake KV and fake Dum-E queue (the one the tick uses); no network."""
import asyncio
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from test_g11_merge_failed_tick import HEAD, NOW, ev, kvl, row4  # noqa: E402
import merge_failed_tick as mft  # noqa: E402

HEAD2 = "d" * 40


def run(k, events):
    if k.loop.is_closed():      # main() closes the KV it was given
        k.loop = asyncio.new_event_loop()
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "e.json")
        with open(f, "w") as h:
            json.dump(events, h)
        lines = []
        rc = mft.main(["--kv", "--events", f, "--apply"], opener=lambda by: k, out=lines.append, clock=lambda: NOW)
    return rc, lines


class MergeFailedRecord(unittest.TestCase):
    def test_one_merge_failed_record_per_ticket_head_and_run(self):      # DoD-2 / AP2
        k = kvl({"1": row4(), "2": row4(row=2, gh_state={"pr": 8, "head_sha": HEAD2}, pr=8)})
        rc, _ = run(k, [ev(run_id=55), ev(run_id=55), ev(ticket="2", head=HEAD2, pr=8, run_id=77)])      # the same run twice in one file
        self.assertEqual(rc, 0)
        reqs = k.stage_sender.requests
        self.assertEqual(sorted((r["row"], r["reason"]) for r in reqs), [("1", "MERGE_FAILED run 55"), ("2", "MERGE_FAILED run 77")])      # 2 tickets, 2 records, the duplicate is not a third
        by = {r["row"]: r for r in reqs}
        for t, head in (("1", HEAD), ("2", HEAD2)):
            self.assertEqual((by[t]["op"], by[t]["payload"]["stage"], by[t]["payload"]["sub_state"]), ("ledger.correct", 4, "rework"), t)
            self.assertEqual(by[t]["payload"]["fields"]["rework_job"]["head"], head, t)      # the record names ITS head
            self.assertTrue(by[t]["key"].startswith("tick-merge-failed-tick-"), by[t]["key"])
        self.assertEqual(k.bucket.row("1")["rework_job"]["head"], HEAD)

    def test_a_repeat_of_the_same_run_and_a_later_run_for_the_same_head_add_no_record(self):
        k = kvl({"1": row4()})
        run(k, [ev(run_id=55)])
        self.assertEqual(len(k.stage_sender.requests), 1)
        before = json.dumps(k.bucket.row("1"), sort_keys=True)
        rc, lines = run(k, [ev(run_id=55)])      # the same run again
        self.assertEqual((rc, len(k.stage_sender.requests)), (0, 1), lines)
        rc, lines = run(k, [ev(run_id=56)])      # another run of the same ticket and head: the open rework job is kept
        self.assertEqual((rc, len(k.stage_sender.requests)), (0, 1), lines)
        self.assertEqual(json.dumps(k.bucket.row("1"), sort_keys=True), before)

    def test_a_dry_run_sends_no_record(self):
        k = kvl({"1": row4()})
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "e.json")
            with open(f, "w") as h:
                json.dump([ev(run_id=55)], h)
            rc = mft.main(["--kv", "--events", f], opener=lambda by: k, out=lambda x: None, clock=lambda: NOW)
        self.assertEqual((rc, k.stage_sender.requests), (0, []))


if __name__ == "__main__":
    unittest.main()
