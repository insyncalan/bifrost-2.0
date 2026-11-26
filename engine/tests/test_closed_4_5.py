"""Plan item 4.5: the closed state is driven by the OBSERVED GitHub close; a mismatch is an alarm. A close seen before the delivery is complete does not close the row (the done-check and
the tag check must still land). LIMIT: who looks at GitHub and sends ISSUE_OBSERVED is not built (5.x); an imported Released row whose tag check is not recorded never closes by itself."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, readapi, scheduler  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402


def seen(t, state, reason=None, ago=0):
    t.do("CI", {"kind": "ISSUE_OBSERVED", "state": state, "reason": reason, "seen_ts": t.ts + 60 - ago})


def alarm(t):
    return (t.s["gh_alarm"] or {}).get("text")


class ObservedClose(unittest.TestCase):
    def test_a_released_row_with_its_tag_check_closes_when_github_closes(self):
        t = XT(8)
        self.assertIsNone(t.s["closed"])
        seen(t, "closed", "completed")
        self.assertEqual((t.s["closed"]["kind"], t.s["closed"]["observed"], alarm(t), t.stage), ("shipped", t.ts, None, 7))

    def test_a_close_at_the_merge_does_not_close_the_row_and_the_checks_still_land(self):
        t = XT(7)
        seen(t, "closed", "completed")
        self.assertEqual((t.s["closed"], alarm(t)), (None, None))              # merged: a GitHub close is expected, nothing to alarm
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        self.assertEqual((t.stage, t.s["closed"]), (7, None))                   # released, the tag check has not passed
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(t.s["closed"]["kind"], "shipped")                      # now nothing is owed: the close GitHub showed counts

    def test_a_failed_tag_check_keeps_it_open(self):
        t = XT(7)
        seen(t, "closed")
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": False})
        self.assertIsNone(t.s["closed"])

    def test_an_open_issue_closes_nothing(self):
        t = XT(8)
        seen(t, "open")
        self.assertEqual((t.s["closed"], alarm(t)), (None, "Released in the Ledger but open on GitHub"))

    def test_github_reopens_a_shipped_row_and_the_label_is_withheld_again(self):
        t = XT(8)
        seen(t, "closed")
        seen(t, "open")
        self.assertEqual((t.s["closed"], t.s["last_void"]["event"], t.stage), (None, "ISSUE_REOPENED", 7))
        self.assertIsNotNone(t.s["blocked_by"])


class Alarms(unittest.TestCase):
    def test_a_close_before_the_delivery_is_an_alarm_at_every_stage_and_the_row_goes_on(self):
        for step, stage in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 5)):
            t = XT(step)
            seen(t, "closed", "not_planned")
            self.assertEqual((alarm(t), t.s["closed"], t.stage), (f"closed on GitHub (not_planned) but not delivered: the Ledger has it at stage {stage}", None, stage))
            self.assertEqual(t.s["gh_alarm"]["to"], "Head")
            self.assertIsNone(t.refused("FDE", {"kind": "HEADER_EDITED"}))        # it is not closed: facts still land

    def test_a_partial_row_closed_on_github_is_an_alarm(self):
        t = XT().reach(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": t.s["pr"]["head"], "merge_sha": "m" * 40})
        seen(t, "closed", "completed")
        self.assertIn("not delivered: the Ledger has it at stage 5", alarm(t))

    def test_the_heads_close_with_the_issue_open_is_an_alarm_until_github_closes(self):
        t = XT(2)
        seen(t, "open")
        t.do("Head", {"kind": "CLOSE", "close_kind": "duplicate", "ref": "T9", "reason": "dup"})
        self.assertEqual(alarm(t), "closed in the Ledger (duplicate) but open on GitHub")
        seen(t, "closed", "duplicate")
        self.assertEqual((alarm(t), t.s["closed"]["kind"]), (None, "duplicate"))
        seen(t, "open")                                                          # GitHub reopened it: the Head's decision stays, and is an alarm
        self.assertEqual((alarm(t), t.s["closed"]["kind"]), ("closed in the Ledger (duplicate) but open on GitHub", "duplicate"))

    def test_the_heads_close_after_a_github_close_ends_the_alarm(self):
        t = XT(2)
        seen(t, "closed", "not_planned")
        t.do("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "T9", "reason": "r"})
        self.assertIsNone(alarm(t))

    def test_a_reopen_in_the_ledger_is_an_alarm_and_the_next_event_does_not_close_it_again(self):
        t = XT(8)
        seen(t, "closed")
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["closed"], alarm(t)), (None, "closed on GitHub, reopened in the Ledger"))
        t.do("FDE", {"kind": "HEADER_EDITED"})
        seen(t, "closed")                                                        # the same thing seen again is not a new close
        self.assertEqual((t.s["closed"], alarm(t)), (None, "closed on GitHub, reopened in the Ledger"))
        seen(t, "open")
        self.assertEqual(alarm(t), "Released in the Ledger but open on GitHub")
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        seen(t, "closed")                                                        # open, then closed: a new close
        self.assertEqual(t.s["closed"]["kind"], "shipped")

    def test_since_stays_while_the_alarm_is_the_same_and_ends_when_the_row_is_merged(self):
        t = XT(6)
        seen(t, "closed")
        since = t.s["gh_alarm"]["since"]
        t.do("FDE", {"kind": "HEADER_EDITED"})
        self.assertEqual(t.s["gh_alarm"]["since"], since)
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        self.assertEqual((t.stage, t.s["gh_alarm"]), (6, None))


class Guards(unittest.TestCase):
    def test_only_ci_reports_and_only_a_real_look(self):
        t = XT(3)
        for role in ("FDE", "Head", "Human", "Product Manager", "Scheduler"):
            self.assertIn("may be signed", t.refused(role, {"kind": "ISSUE_OBSERVED", "state": "open", "seen_ts": t.ts}))
        for ev in ({"state": "unknown", "seen_ts": t.ts}, {"state": "open"}, {"seen_ts": t.ts}, {"state": None, "seen_ts": t.ts}, {"state": "open", "seen_ts": t.ts + 99999}, {"state": "open", "seen_ts": 1.5}, {"state": "not checked", "seen_ts": t.ts}):
            self.assertIsNotNone(t.refused("CI", dict(ev, kind="ISSUE_OBSERVED")), ev)
        self.assertIsNone(t.s["gh"])

    def test_an_older_look_cannot_replace_a_newer_one(self):
        t = XT(3)
        seen(t, "closed")
        self.assertIn("older look", t.refused("CI", {"kind": "ISSUE_OBSERVED", "state": "open", "seen_ts": t.s["gh"]["seen_ts"] - 1}))
        self.assertEqual(t.s["gh"]["state"], "closed")

    def test_a_closed_row_still_refuses_everything_else(self):
        t = XT(8)
        seen(t, "closed")
        for role, ev in (("Head", {"kind": "PIN", "reason": "r"}), ("FDE", {"kind": "HEADER_EDITED"}), ("Head", {"kind": "TAG_CHECK", "passed": True})):
            self.assertIn("only REOPEN", t.refused(role, ev))

    def test_a_look_is_not_evidence_and_does_not_hand_an_imported_row_over(self):
        t = XT(2)
        seen(t, "open")
        self.assertEqual(t.s["work_state"], "queued")
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 7, "stage": 8, "title": "t", "owner": "cap", "release": "1.3.3", "src": "release.json", "pr": 5, "tagged": True}, {"row": 8, "stage": 3, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}], "f.json", 1_700_000_000, XE)
        for row in ("7", "8"):
            r = ledger.submit(con, {"ticket": row, "event": {"kind": "ISSUE_OBSERVED", "state": "closed", "seen_ts": 1_700_000_050}, "signed_by": "CI", "order_ref": "o", "ts": 1_700_000_100}, XE)
            self.assertEqual(r["status"], "accepted", r)
        got = {r["ticket"]: (r["stage"], r["closed"], r["alarm"]) for r in readapi.tickets(con)["tickets"]}
        self.assertEqual(got["7"], (7, None, None))                              # its tag check is not recorded: not closed by itself
        self.assertEqual(got["8"], (3, None, "closed on GitHub but not delivered: the Ledger has it at stage 3"))


class Shown(unittest.TestCase):
    def test_the_read_api_lists_the_alarms_and_a_closed_row_has_no_clock(self):
        con = db.migrate(db.connect())
        a, b = XT(3), XT(8)
        seen(a, "closed")
        seen(b, "closed")
        for k, t in (("A", a), ("B", b)):
            for n, (by, ev, ts) in enumerate(t.log):
                assert ledger.submit(con, {"ticket": k, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        self.assertEqual(readapi.route(con, "/api/alarms")[0], 200)
        self.assertEqual([(r["ticket"], r["alarm"]["to"], r["alarm"]["since"]) for r in readapi.alarms(con)], [("A", "Head", a.ts)])
        self.assertEqual([(r["ticket"], r["github"], r["closed"]) for r in readapi.tickets(con)["tickets"]], [("A", "closed", None), ("B", "closed", "shipped")])
        self.assertEqual(scheduler.due("B", b.s, b.ts + 10**7), [])
        before = [tuple(r) for r in con.execute("SELECT ticket, stage, flags, snapshot FROM tickets ORDER BY ticket")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT ticket, stage, flags, snapshot FROM tickets ORDER BY ticket")], before)


if __name__ == "__main__":
    unittest.main()
