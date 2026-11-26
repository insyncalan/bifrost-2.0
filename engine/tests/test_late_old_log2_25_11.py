"""25-11 12:38, the reader of ruling b and of list 18 no. 1 (repairs of 472a4b0 and b490337): a revert that older code DID land stays landed, only the reopening that does not fold with it is folded without it; the listed line is of those only, and a row of ruling b rebuilds to what it is live. A builder given after a scope
change, also while another PR was open, stays when that PR's part is dropped."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_late_old_log_25_11 import CL, DONE, REOPEN, REVERT, old  # noqa: E402
from test_rulings_0737_25_11 import parts  # noqa: E402
from test_rebuild_r2_25_11 import rows, stopped  # noqa: E402
from xhelpers import H2, XE, XT  # noqa: E402


def late(con):
    return [x["seq"] for x in readapi.ticket(con, "T").get("rule_changed") or [] if x["what"] == "late"]


def seqs(con):
    return [r[0] for r in con.execute("SELECT seq FROM events WHERE json_extract(event, '$.kind') = 'PR_REVERTED' ORDER BY seq")]


class OnlyTheOne(unittest.TestCase):
    def test_what_landed_stays_landed(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE, CL, REVERT, REOPEN)                                  # the first did not land (0715c9e), the second did
        ledger.rebuild(con, XE)
        s = view(ledger.load_state(con, "T"))
        self.assertEqual((s["merged"], s["stage"], late(con)), (None, 4, seqs(con)[:1]))

    def test_both_when_neither_landed(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE, CL, REVERT, REOPEN, DONE)
        ledger.rebuild(con, XE)
        self.assertEqual((bool(view(ledger.load_state(con, "T"))["merged"]), late(con)), (True, seqs(con)))

    def test_two_before_the_event_that_needs_both(self):
        con, t = old(7, CL, REVERT, REOPEN, CL, REVERT, REOPEN, DONE)
        ledger.rebuild(con, XE)
        self.assertEqual((bool(view(ledger.load_state(con, "T"))["done"]), late(con)), (True, seqs(con)))

    def test_a_frozen_row_the_same(self):
        for events, merged in (((CL, REVERT, REOPEN, DONE, CL, REVERT, REOPEN), False), ((CL, REVERT, REOPEN, DONE, CL, REVERT, REOPEN, DONE), True)):
            con, t = old(7, *events)
            st = ledger.load_state(con, "T")
            con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(dict(st, status="error", error={"message": "x"})),))
            self.assertEqual(bool(view(ledger.current(con, "T", XE))["merged"]), merged)

    def test_live_is_rebuilt_after_a_close_of_today(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE)
        ledger.rebuild(con, XE)
        for n, (by, ev) in enumerate((CL, REVERT, REOPEN)):
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"n{n}", "ts": t.ts + 9000 + 60 * n}, XE)["status"], "accepted")
        was = [tuple(r) for r in con.execute("SELECT ticket, stage, snapshot FROM tickets")]
        first = late(con)
        ledger.rebuild(con, XE)
        self.assertEqual(late(con), first)
        self.assertEqual([tuple(r) for r in con.execute("SELECT ticket, stage, snapshot FROM tickets")], was)

    def test_what_does_not_fold_either_way_still_stops(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE, ("Head", {"kind": "MERGED", "head": "b" * 40, "merge_sha": "x"}))
        was = rows(con)[0]
        ledger.rebuild(con, XE)                                                                        # R2 (ALAN 25-11 12:47): that ticket alone, with its place
        self.assertEqual(stopped(self, con, was)["seq"], con.execute("SELECT max(seq) FROM events").fetchone()[0])  # moved with R2 (ALAN 12:47 FINAL): was RuntimeError


class ReadApi(unittest.TestCase):
    def test_what_the_read_api_shows_of_a_log_that_folds_only_so(self):
        con, t = old(7, CL, REVERT, REOPEN, DONE)
        ledger.rebuild(con, XE)
        got = readapi.ticket(con, "T")
        self.assertEqual((got["stage"], got["closed"], got["blocked_by"], got["evidence"]["merged"]["pr"], got["gates"]["MERGE_ARGOS"], got["gates"]["DONE"]), (6, None, "waiting for an exact release tag", 2100, True, False))
        self.assertEqual([(x["what"], x["seq"]) for x in got["rule_changed"]], [("late", seqs(con)[0])])
        self.assertEqual([r["ticket"] for r in readapi.rule_changed(con)], ["T"])
        alarms = readapi.alarms(con)
        self.assertEqual([(r["ticket"], r["alarm"]["to"]) for r in alarms], [("T", "Head")])
        self.assertIn("the revert did not land: the Head decides", alarms[0]["alarm"]["text"])
        con, t = old(7, CL, REVERT, REOPEN)                                                            # one that folds with it: landed, no alarm, nothing listed
        ledger.rebuild(con, XE)
        self.assertEqual((readapi.ticket(con, "T")["stage"], readapi.alarms(con), readapi.ticket(con, "T")["evidence"]["merged"]), (4, [], None))


class Builder(unittest.TestCase):
    def test_given_after_the_scope_change_while_another_pr_was_open(self):
        for second in (False, True):
            t = XT(7)
            t.do("Head", {"kind": "SCOPE_CHANGE"})
            t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
            t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})
            for _ in range(2):
                self.assertIsNone(parts(t, 2, 2))
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"})
            self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}))
            if second:
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": "v1"})
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            for _ in range(2):
                self.assertIsNone(parts(t, 1, 1))
            self.assertEqual((t.s["builder"] or {}).get("actor"), "fde-8" if second else "fde-7")


if __name__ == "__main__":
    unittest.main()
