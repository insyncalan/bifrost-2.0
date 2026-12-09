"""Row 2221 after main's row 2276: a stage move leaves the tick as ONE request to the Dum-E queue (send_stage), so the tick logs it at REQUEST time.
The event line of the move has kind 'requested' (the same keys as a write line), is appended BEFORE send_stage, and claims nothing about the row: the tower's DONE or REFUSED is a later,
separate event and is never claimed by the request line. A request that cannot be sent marks its line not_applied. set_release and set_p_rank stay 'write' lines. Fake guard, fake sender; no queue."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
from test_defect_2221 import Env, KNOWN, row  # noqa: E402


class Requested(unittest.TestCase):
    def tearDown(self):
        from test_defect_2221 import ENVS
        while ENVS:
            e = ENVS.pop()
            e.kv.close()
            e.tmp.cleanup()

    def env(self, rows, sender=None):
        e = Env(rows)
        e.sender = sender or FakeStageSender()
        e.kv.stage_sender = e.sender
        e.sender.bind(e.kv)
        return e

    def test_a_stage_move_appends_one_requested_line_before_the_request(self):
        e = self.env({"1": row(1, stage_numbering=2)})
        seen = []
        orig = kv_ledger.KVLedger.send_stage

        def spy(self_, *a, **k):
            seen.append(len(e.lines()))      # lines on disk when the request leaves
            return orig(self_, *a, **k)
        kv_ledger.KVLedger.send_stage = spy
        try:
            e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        finally:
            kv_ledger.KVLedger.send_stage = orig
        ev = e.lines()
        self.assertEqual(seen, [1])      # the line was there BEFORE the request
        self.assertEqual(len(e.sender.requests), 1)      # 1 request
        self.assertEqual([x["kind"] for x in ev], ["requested"])      # 1 move, 1 line, never a 'write' line
        self.assertEqual((ev[0]["ticket"], ev[0]["cmd"], ev[0]["by"]), ("1", "move", "Jarvis"))
        self.assertIn("stage", ev[0]["field"].split("+"))
        self.assertEqual((ev[0]["before"]["stage"], ev[0]["after"]["stage"]), (1, 2))

    def test_a_request_line_claims_nothing_about_the_row(self):
        e = self.env({"1": row(1, stage_numbering=2)}, FakeStageSender())      # a sender that records and applies nothing is not used: bind below
        e.sender.bucket = e.sender.guard = None
        e.sender.ledger = None      # the request is sent and nothing reaches the row (the tower has not answered)
        e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        rows = {"1": json.loads(e.bucket.d["1"][0])}
        self.assertEqual(rows["1"]["stage"], 1)
        rc, lines = kv_ledger.verify_log(e.path, rows)
        self.assertEqual((rc, lines), (0, []))      # the row did not move and the log does not call that a disagreement

    def test_an_unsent_request_is_marked_not_applied(self):
        e = self.env({"1": row(1, stage_numbering=2)}, FakeStageSender(raises=kv_ledger.QueueUnreachable()))
        with self.assertRaises(kv_ledger.QueueUnreachable):
            e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        ev = e.lines()
        self.assertEqual([x["kind"] for x in ev], ["requested", "not_applied"])      # 1 request line, 1 not_applied naming it
        self.assertEqual(ev[1]["of"], ev[0]["id"])

    def test_a_failed_event_append_stops_the_request(self):
        e = self.env({"1": row(1, stage_numbering=2)})
        e.log.path = os.path.join(e.tmp.name, "no-such-dir", "events.jsonl")
        with self.assertRaises(kv_ledger.EventLogError):
            e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        self.assertEqual(len(e.sender.requests), 0)      # 0 requests: the append came first and failed

    def test_a_forged_requested_line_is_not_checked(self):
        e = self.env({"1": row(1, stage_numbering=2)})
        e.kv.move("1", "2", cmd="move", reason="r", apply=True)
        ev = e.lines()
        bad = dict(ev[0], extra="x")
        with open(e.path, "w") as f:
            f.write(json.dumps(bad, sort_keys=True) + "\n")
        with self.assertRaises(kv_ledger.NotChecked):
            kv_ledger.read_log(e.path)

    def test_set_release_still_logs_a_write_line(self):
        e = self.env({"2": row(6)})
        e.kv.set_release("2", "1.2", KNOWN, cmd="release", reason="r", apply=True)
        self.assertEqual([x["kind"] for x in e.lines()], ["write"])


if __name__ == "__main__":
    unittest.main()
