"""Row 2392: a ticket marked with the label `no-code` (no code change, no PR) goes 2 -> 3 on a Romanoff DONECHECK line, passes QA at 3 on that line and closes to 5 on a closed issue, with no PR.
The row field no_code true is set at 2 -> 3 (guard #1428 reads the ROW field and refuses to set or change it at stage 4+). Hawkeye's read of 52ffc76b: a fake KV hid that kv_ledger.MOVE_FIELDS has no no_code, so these tests run the REAL KVLedger (kv_ledger.move, send_stage, write_row) over the fake bucket and the fake Dum-E queue of the other row tests (kvfake_merge), and the guard they carry (tower-ref + the pinned patches).
KNOWN BLOCKER (test_nocode_close_is_refused_by_the_guard_without_the_1428_patch): that guard has no no-code close rule, so the PR-less stage 5 write is refused (MERGED_PR_FIRST); the tower runs #1428. Nothing real is read: no KV, GitHub, tower or network."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import exit_tick_kv  # noqa: E402
import kvfake_merge as fk  # noqa: E402
import nocode_route  # noqa: E402
from test_g11_v1_n1a_exit_kv import NEW2, H1, trig  # noqa: E402

LINE = "APPROVE-DONECHECK nocode by Romanoff\n"


def row(stage, **k):
    base = {"row": 2384, "stage": stage, "stage_numbering": 2, "owner": "parker"}
    if stage in (3, 4):
        base["sub_state"] = {3: "qa", 4: "ready_to_merge"}[stage]
    return dict(base, **k)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def donecheck(self, row_id, text=LINE + "more lines\n"):
        with open(os.path.join(self.dir, "%s.md" % row_id), "w") as f:
            f.write(text)


class T(Base):
    def test_nocode_ticket_moves_2_to_3_on_donecheck(self):
        """AP1, through the REAL KVLedger: no_code true is written at stage 2, then kvl.move 2 -> 3 carries qa_assignee only (MOVE_FIELDS has no no_code)"""
        self.donecheck("2384")
        kv = fk.kvl({"2384": row(2)})      # no PR, no gh_state, no READY_FOR_QA event
        labels = {"2384": ["bug", "no-code"]}
        tickets, revs, lines = exit_tick_kv.kv_tickets(kv, {}, labels_of=labels.get, donecheck_dir=self.dir)
        self.assertIs(tickets["2384"]["no_code"], True)
        moves, nc = exit_tick_kv.kv_nocode_moves(kv, tickets, revs, apply=True)
        self.assertEqual(nc, [])
        self.assertEqual([m["ticket"] for m in moves], ["2384"])
        r = kv.bucket.row("2384")
        self.assertEqual((r["stage"], r["qa_assignee"], r["no_code"]), (3, "hawkeye", True))
        sent = kv.stage_sender.requests
        self.assertEqual(len(sent), 1)
        self.assertEqual(sorted(sent[0]["payload"]["fields"]), ["entered", "qa_assignee"])      # no_code never travels in the stage request

    def test_a_refused_no_code_write_or_move_is_listed_not_raised(self):
        self.donecheck("2384")
        kv = fk.kvl({"2384": row(2)})
        tickets, revs, _ = exit_tick_kv.kv_tickets(kv, {}, labels_of=lambda t: ["no-code"], donecheck_dir=self.dir)
        def boom(*a, **k):
            raise RuntimeError("the guard said no")
        kv.write_row = boom
        moves, nc = exit_tick_kv.kv_nocode_moves(kv, tickets, revs, apply=True)
        self.assertEqual(moves, [])
        self.assertTrue(nc and nc[0].startswith("NOT CHECKED") and "the guard said no" in nc[0], nc)
        self.assertEqual(kv.bucket.row("2384")["stage"], 2)
        self.assertEqual(kv.stage_sender.requests, [])
        with self.assertRaises(kv_ledger.Refused):      # what Hawkeye showed: a move that carried no_code would be Refused, which the route never sends
            kv_ledger.check_move_args("c", "r", {"no_code": True}, kv_ledger.UNSET)

    def test_nocode_ticket_qa_done_check_and_close_to_5(self):
        self.donecheck("2384")
        kv = fk.kvl({"2384": row(3, qa_assignee="hawkeye", no_code=True)})
        r = nocode_route.qa_done_check(kv, "2384", self.dir, now=1000, apply=True)      # QA at 3 is the done-check: 3 -> 4
        self.assertTrue(r["applied"], r)
        got = kv.bucket.row("2384")
        self.assertEqual((got["stage"], got["sub_state"], got["no_code"]), (4, "ready_to_merge", True))
        self.assertEqual(got["qa_events"][-1]["type"], "QA_PASSED")
        self.assertEqual(got["qa_events"][-1]["cause"], "donecheck")
        self.assertEqual(kv.stage_sender.requests, [])      # as qa_record does it live: one guard write, because the live Dum-E consumer drops qa_events from a ledger.correct payload
        r = nocode_route.close_to_5(kv, "2384", False, self.dir, now=1001, apply=True)      # an open issue never closes to 5
        self.assertFalse(r["applied"])
        self.assertEqual(kv.bucket.row("2384")["stage"], 4)

    def test_nocode_close_reaches_5_through_the_stage_queue(self):
        """4 -> 5 on the row field, the done-check line and a closed issue: ONE stage request (no in-process guard.write). The guard of these tests (tower-ref + the pinned patches) has no MERGED_PR_FIRST rule and no #1428 rule: whether the INSTALLED guard takes it is NOT CHECKED here (#1428 is the tower's)"""
        self.donecheck("2384")
        kv = fk.kvl({"2384": row(4, no_code=True)})
        r = nocode_route.close_to_5(kv, "2384", True, self.dir, now=1002, apply=True)
        self.assertTrue(r["applied"], r)
        got = kv.bucket.row("2384")
        self.assertEqual((got["stage"], got["no_code"]), (5, True))
        self.assertEqual(sorted(kv.stage_sender.requests[0]["payload"]["fields"]), ["entered", "sub_state"])      # only fields the live consumer keeps (entered; sub_state null at stage 5, #1426); no disposition, the guard takes the signed done-check
        self.assertEqual(len(kv.stage_sender.requests), 1)

    def test_a_refused_close_is_listed_as_not_checked(self):
        self.donecheck("2384")
        kv = fk.kvl({"2384": row(4, no_code=True)})
        kv.stage_sender.raises = RuntimeError("MERGED_PR_FIRST: link a merged PR first")
        r = nocode_route.close_to_5(kv, "2384", True, self.dir, now=1002, apply=True)
        self.assertFalse(r["applied"])
        self.assertTrue(r["notes"][0].startswith("NOT CHECKED") and "MERGED_PR_FIRST" in r["notes"][0], r["notes"])
        self.assertEqual(kv.bucket.row("2384")["stage"], 4)

    def test_unmarked_ticket_behaviour_unchanged(self):
        self.donecheck("2384")      # a DONECHECK line alone never moves an unmarked ticket
        kv = fk.kvl({"2384": row(2), "9": dict(NEW2)})
        base = exit_tick_kv.kv_tickets(kv, {"9": trig("9", H1, 7)})
        for lab in (None, lambda t: ["bug", "P0"], lambda t: []):
            got = exit_tick_kv.kv_tickets(kv, {"9": trig("9", H1, 7)}, labels_of=lab, donecheck_dir=self.dir)
            self.assertEqual(got, base)
        self.assertNotIn("no_code", base[0]["2384"])
        moves, nc = exit_tick_kv.kv_nocode_moves(kv, base[0], base[1], apply=True)
        self.assertEqual((moves, nc), ([], []))
        self.assertEqual(kv.stage_sender.requests, [])
        self.assertNotIn("no_code", kv.bucket.row("2384"))
        self.donecheck("5")
        kv3, kv4 = fk.kvl({"5": row(3, qa_assignee="hawkeye")}), fk.kvl({"5": row(4)})      # no no_code on the row: refused
        r3 = nocode_route.qa_done_check(kv3, "5", self.dir, now=1, apply=True)
        r4 = nocode_route.close_to_5(kv4, "5", True, self.dir, now=1, apply=True)
        self.assertFalse(r3["applied"] or r4["applied"])
        self.assertEqual((kv3.stage_sender.requests, kv4.stage_sender.requests), ([], []))

    def test_donecheck_by_other_name_ignored(self):
        for text in ("APPROVE-DONECHECK nocode by Wanda\n", "APPROVE-DONECHECK nocode by Romanoff x\n", "\nAPPROVE-DONECHECK nocode by Romanoff\n", "APPROVE-DONECHECK abcd1234 by Romanoff\n", "APPROVE-DONECHECK  nocode by Romanoff\n", ""):
            self.donecheck("2384", text)
            self.assertFalse(nocode_route.donecheck_ok("2384", self.dir), text)
        self.assertFalse(nocode_route.donecheck_ok("2384", os.path.join(self.dir, "missing")))
        self.assertFalse(nocode_route.donecheck_ok("../x", self.dir))
        kv = fk.kvl({"2384": row(2)})
        self.donecheck("2384", "APPROVE-DONECHECK nocode by Wanda\n")
        tickets, revs, _ = exit_tick_kv.kv_tickets(kv, {}, labels_of=lambda t: ["no-code"], donecheck_dir=self.dir)
        self.assertNotIn("no_code", tickets["2384"])

    def test_marked_ticket_with_pr_event_unchanged(self):
        self.donecheck("9")
        kv = fk.kvl({"9": dict(NEW2)})
        ev = {"9": trig("9", H1, 7)}
        base = exit_tick_kv.kv_tickets(kv, ev)
        got = exit_tick_kv.kv_tickets(kv, ev, labels_of=lambda t: ["no-code"], donecheck_dir=self.dir)
        self.assertEqual(got[0]["9"]["ready_for_qa"], base[0]["9"]["ready_for_qa"])
        self.assertIsNotNone(got[0]["9"]["ready_for_qa"])
        self.assertNotIn("no_code", got[0]["9"])      # the PR route stays the route for a ticket with a PR event


if __name__ == "__main__":
    unittest.main()
