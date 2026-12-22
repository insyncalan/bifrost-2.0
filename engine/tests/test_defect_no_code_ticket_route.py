"""Row 2392: a ticket marked with the label `no-code` (no code change, no PR) goes 2 -> 3 on a Romanoff DONECHECK line, passes QA at 3 on that line and closes to 5 on a closed issue, with no PR.
Fakes only: a fake KV ledger (real kv_ledger.plan_move, revisions), a fake ledger guard, temp dirs. No real KV, GitHub, tower or network.
KNOWN BLOCKER (stated in test_nocode_close_real_guard_text_still_refuses): the live ledger_guard rule MERGED_PR_FIRST (row 2298) refuses a PR-less stage 5 under stage numbering 2 even with a disposition; the tools side builds the close, the guard needs a tower-patch."""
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
from test_g11_v1_n1a_exit_kv import FakeKV, NEW2, H1, trig  # noqa: E402

MERGED_PR_FIRST = "row %s: link a merged PR first (ledger.setpr), stage %s"      # the live guard's refusal text (fixtures ledger_guard.live-e5d34ee1.py:309)
ROW4 = {"stage": 4, "sub_state": "ready_to_merge", "stage_numbering": 2, "no_code": True}
ROW3 = {"stage": 3, "sub_state": "qa", "stage_numbering": 2, "qa_assignee": "hawkeye", "no_code": True}


class GuardFakeKV(FakeKV):
    """FakeKV plus write_row, which goes through a fake guard the test chooses (strict = the live MERGED_PR_FIRST rule, open = a guard patched to take the no-code close)"""
    def __init__(self, rows, guard=None):
        super().__init__(rows)
        self.guard_fn, self.writes = guard, []

    def move(self, ticket, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=None):
        res = super().move(ticket, step, cmd, reason, apply=apply, sub_state=sub_state, fields=fields, if_rev=if_rev)
        if res["applied"] and fields:      # KVLedger.move sets fields in the same write
            self.r[ticket] = dict(self.r[ticket], **fields)
        return res

    def write_row(self, ticket, new, last, old, cmd, reason, by=None):
        self.writes.append((ticket, new, last, cmd))
        if last != self.rev[ticket]:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read" % ticket)
        if self.guard_fn is not None:
            self.guard_fn(ticket, old, new)
        self.r[ticket] = new
        self.rev[ticket] += 1
        return self.rev[ticket]


def strict_guard(ticket, old, new):
    if new.get("stage_numbering") == 2 and new.get("stage") in (5, 6) and not (new.get("pr") or (new.get("gh_state") or {}).get("pr")):
        raise RuntimeError(MERGED_PR_FIRST % (ticket, new.get("stage")))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def donecheck(self, row, text="APPROVE-DONECHECK nocode by Romanoff\nmore lines\n"):
        with open(os.path.join(self.dir, "%s.md" % row), "w") as f:
            f.write(text)


class T(Base):
    def test_nocode_ticket_moves_2_to_3_on_donecheck(self):
        self.donecheck("2384")
        kv = GuardFakeKV({"2384": {"stage": 2, "stage_numbering": 2}})      # no PR, no gh_state, no READY_FOR_QA event
        labels = {"2384": ["bug", "no-code"]}
        tickets, revs, lines = exit_tick_kv.kv_tickets(kv, {}, labels_of=labels.get, donecheck_dir=self.dir)
        self.assertIs(tickets["2384"]["no_code"], True)
        moves, nc = exit_tick_kv.kv_nocode_moves(kv, tickets, revs, apply=True)
        self.assertEqual(nc, [])
        self.assertEqual([m["ticket"] for m in moves], ["2384"])
        self.assertEqual(kv.r["2384"]["stage"], 3)
        self.assertEqual(kv.r["2384"]["qa_assignee"], "hawkeye")
        self.assertIs(kv.r["2384"]["no_code"], True)      # guard #1428 reads the ROW field; it is set here at stage 2 -> 3, never later
        self.assertEqual(kv.calls[0]["if_rev"], 1)

    def test_nocode_ticket_qa_done_check_and_close_to_5(self):
        import nocode_route
        self.donecheck("2384")
        kv = GuardFakeKV({"2384": dict(ROW3)})
        # QA at 3 is the done-check: 3 -> 4 on the DONECHECK line
        r = nocode_route.qa_done_check(kv, "2384", self.dir, now=1000, apply=True)
        self.assertTrue(r["applied"], r)
        row = kv.r["2384"]
        self.assertEqual((row["stage"], row["sub_state"]), (4, "ready_to_merge"))
        self.assertEqual(row["qa_events"][-1]["type"], "QA_PASSED")
        self.assertEqual(row["qa_events"][-1]["cause"], "donecheck")
        # an open issue never closes to 5
        r = nocode_route.close_to_5(kv, "2384", False, self.dir, now=1001, apply=True)
        self.assertFalse(r["applied"])
        self.assertEqual(kv.r["2384"]["stage"], 4)
        # a closed issue + label + DONECHECK line closes to 5 through a guard that takes it
        kv.guard_fn = lambda t, old, new: None
        r = nocode_route.close_to_5(kv, "2384", True, self.dir, now=1002, apply=True)
        self.assertTrue(r["applied"], r)
        self.assertEqual(kv.r["2384"]["stage"], 5)
        self.assertIs(kv.r["2384"]["no_code"], True)
        self.assertEqual(kv.r["2384"]["disposition"]["kind"], "shipped")

    def test_nocode_close_real_guard_text_still_refuses(self):
        """the blocker, not hidden: the live guard rule refuses this write; the close function reports it and writes nothing"""
        import nocode_route
        self.donecheck("2384")
        kv = GuardFakeKV({"2384": dict(ROW4)}, guard=strict_guard)
        r = nocode_route.close_to_5(kv, "2384", True, self.dir, now=1002, apply=True)
        self.assertFalse(r["applied"])
        self.assertIn("NOT CHECKED", r["notes"][0])
        self.assertIn("link a merged PR first", r["notes"][0])
        self.assertEqual(kv.r["2384"]["stage"], 4)

    def test_unmarked_ticket_behaviour_unchanged(self):
        import nocode_route
        self.donecheck("2384")      # a DONECHECK line alone never moves an unmarked ticket
        kv = GuardFakeKV({"2384": {"stage": 2, "stage_numbering": 2}, "9": dict(NEW2)})
        base = exit_tick_kv.kv_tickets(kv, {"9": trig("9", H1, 7)})
        for lab in (None, lambda t: ["bug", "P0"], lambda t: []):
            got = exit_tick_kv.kv_tickets(kv, {"9": trig("9", H1, 7)}, labels_of=lab, donecheck_dir=self.dir)
            self.assertEqual(got, base)
        self.assertNotIn("no_code", base[0]["2384"])
        moves, nc = exit_tick_kv.kv_nocode_moves(kv, base[0], base[1], apply=True)
        self.assertEqual((moves, nc), ([], []))
        self.assertEqual(kv.calls, [])
        kv3, kv4 = GuardFakeKV({"5": {k: v for k, v in ROW3.items() if k != "no_code"}}), GuardFakeKV({"5": {k: v for k, v in ROW4.items() if k != "no_code"}})
        self.donecheck("5")
        r3 = nocode_route.qa_done_check(kv3, "5", self.dir, now=1, apply=True)      # no no_code on the row: refused
        r4 = nocode_route.close_to_5(kv4, "5", True, self.dir, now=1, apply=True)
        self.assertFalse(r3["applied"] or r4["applied"])
        self.assertEqual((kv3.writes, kv4.writes), ([], []))

    def test_donecheck_by_other_name_ignored(self):
        import nocode_route
        for text in ("APPROVE-DONECHECK nocode by Wanda\n", "APPROVE-DONECHECK nocode by Romanoff x\n", "\nAPPROVE-DONECHECK nocode by Romanoff\n", "APPROVE-DONECHECK abcd1234 by Romanoff\n", "APPROVE-DONECHECK  nocode by Romanoff\n", ""):
            self.donecheck("2384", text)
            self.assertFalse(nocode_route.donecheck_ok("2384", self.dir), text)
        self.assertFalse(nocode_route.donecheck_ok("2384", os.path.join(self.dir, "missing")))
        self.assertFalse(nocode_route.donecheck_ok("../x", self.dir))
        kv = GuardFakeKV({"2384": {"stage": 2, "stage_numbering": 2}})
        self.donecheck("2384", "APPROVE-DONECHECK nocode by Wanda\n")
        tickets, revs, _ = exit_tick_kv.kv_tickets(kv, {}, labels_of=lambda t: ["no-code"], donecheck_dir=self.dir)
        self.assertNotIn("no_code", tickets["2384"])

    def test_marked_ticket_with_pr_event_unchanged(self):
        self.donecheck("9")
        kv = GuardFakeKV({"9": dict(NEW2)})
        ev = {"9": trig("9", H1, 7)}
        base = exit_tick_kv.kv_tickets(kv, ev)
        got = exit_tick_kv.kv_tickets(kv, ev, labels_of=lambda t: ["no-code"], donecheck_dir=self.dir)
        self.assertEqual(got[0]["9"]["ready_for_qa"], base[0]["9"]["ready_for_qa"])
        self.assertIsNotNone(got[0]["9"]["ready_for_qa"])
        self.assertNotIn("no_code", got[0]["9"])      # the PR route stays the route for a ticket with a PR event

    def test_row_field_no_code_is_not_changed_after_stage_4_by_the_route(self):
        """guard #1428 refuses setting or changing no_code at stage 4+: the route sets it only at 2 -> 3 and a later write keeps it as it is"""
        import nocode_route
        self.donecheck("2384")
        kv = GuardFakeKV({"2384": dict(ROW3)})
        def guard(t, old, new):      # a faithful fake of ledger_guard.no_code_change
            if old.get("stage", 0) >= 4 and old.get("no_code") != new.get("no_code"):
                raise RuntimeError("no_code is not set or changed at stage 4 or higher")
        kv.guard_fn = guard
        self.assertTrue(nocode_route.qa_done_check(kv, "2384", self.dir, now=1000, apply=True)["applied"])
        self.assertTrue(nocode_route.close_to_5(kv, "2384", True, self.dir, now=1001, apply=True)["applied"])
        self.assertIs(kv.r["2384"]["no_code"], True)


if __name__ == "__main__":
    unittest.main()
