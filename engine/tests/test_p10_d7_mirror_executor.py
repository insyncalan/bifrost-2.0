"""P10 D7: the board mirror executor. It reads BOARD_SET orders from the ledger that have no matching BOARD_MIRRORED, sends one project.field.set (requester ledger_sync) through the
Dum-E transport, and on ok records BOARD_MIRRORED(field, value, written_ts = the transport reply time). Fake transport only: no network, no board."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

T0 = 1_795_000_000
NOW = T0 + 10_000


class Fake:
    def __init__(self, ts=T0 + 500, fail=0):
        self.calls, self.ts, self.fail = [], ts, fail

    def __call__(self, op, args):
        self.calls.append((op, args))
        if self.fail:
            self.fail -= 1
            return {"status": "failed", "detail": "boom"}
        return {"status": "done", "detail": {"fields": 1}, "ts": self.ts}


class D7(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, board_mirror_step
        self.dume, self.step = dume, board_mirror_step
        self.tmp = tempfile.TemporaryDirectory(prefix="d7-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        self.n = {}
        self.put("1", "TICKET_CREATED", stage=0, title="t")

    def put(self, ticket, kind, stage=None, **body):
        gw = self.dume.Gateway(self.db, now=lambda: NOW, backup=False, catch_up=False)
        try:
            self.n[ticket] = gw.last_seq(ticket) + 1
            env = {"ticket": ticket, "seq": self.n[ticket], "source": "engine", "source_id": f"{ticket}-{self.n[ticket]}-{kind}", "event": dict(body, kind=kind), "actor": "dume-bot", "role": "Engine", "ts": T0}
            if stage is not None:
                env["stage"] = stage
            got = gw.append(env)
            self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def order(self, field="status", value="2 Build", ticket="1", item="PVTI_item1"):
        extra = {} if item is None else {"item_id": item}
        self.put(ticket, "BOARD_SET", field=field, value=value, key=f"k{self.n.get(ticket, 0)}", **extra)

    def run_step(self, tr, now=NOW):
        return self.step.run(self.db, tr, now)

    def board(self, ticket="1"):
        gw = self.dume.Gateway(self.db, now=lambda: NOW, backup=False, catch_up=False)
        try:
            return (gw.state(ticket) or {}).get("board")
        finally:
            gw.close()

    def test_a_board_set_order_is_executed_and_recorded(self):
        self.order()
        tr = Fake()
        self.run_step(tr)
        self.assertEqual(len(tr.calls), 1)
        op, args = tr.calls[0]
        self.assertEqual(op, "project.field.set")
        self.assertEqual(args["payload"]["field"], "status")
        self.assertEqual(args["payload"]["value"], "2 Build")
        self.assertEqual(self.board()["status"]["value"], "2 Build")
        self.assertEqual(self.board()["status"]["written_ts"], T0 + 500)

    def test_requester_is_ledger_sync(self):
        from bifrost import gh_dume
        got = gh_dume.DumeGh(Fake()).field_set("insyncalan/clark", "1", "status", "2 Build")
        self.assertEqual(got, T0 + 500)
        self.assertEqual(gh_dume.DumeGh(None).field_request("insyncalan/clark", "1", "status", "2 Build")["requester"], "ledger_sync")

    def test_second_run_sends_nothing(self):
        self.order()
        self.run_step(Fake())
        tr = Fake()
        self.run_step(tr)
        self.assertEqual(tr.calls, [])

    def test_a_failed_send_records_nothing_and_the_next_run_retries(self):
        self.order()
        tr = Fake(fail=1)
        got = self.run_step(tr)
        self.assertIsNone(self.board())
        self.assertEqual(got["exit"], 2)
        self.assertIn("boom", got["said"])
        self.run_step(tr)
        self.assertEqual(len(tr.calls), 2)
        self.assertEqual(self.board()["status"]["value"], "2 Build")

    def test_a_reply_without_a_time_records_nothing(self):
        self.order()
        got = self.run_step(lambda op, a: {"status": "done", "detail": {}})
        self.assertIsNone(self.board())
        self.assertEqual(got["exit"], 2)

    def test_an_already_mirrored_same_value_sends_nothing(self):
        self.put("1", "BOARD_MIRRORED", field="status", value="2 Build", written_ts=T0 + 5)
        self.order()
        tr = Fake()
        self.run_step(tr)
        self.assertEqual(tr.calls, [])

    def test_a_newer_order_for_the_same_field_sends_again(self):
        self.order()
        self.run_step(Fake())
        self.order(value="3 Review")
        tr = Fake(ts=T0 + 900)
        self.run_step(tr)
        self.assertEqual(len(tr.calls), 1)
        self.assertEqual(self.board()["status"], {"value": "3 Review", "written_ts": T0 + 900, "source": "engine"})

    def test_only_the_newest_order_per_field_is_sent(self):
        self.order()
        self.order(value="3 Review")
        tr = Fake()
        self.run_step(tr)
        self.assertEqual([c[1]["payload"]["value"] for c in tr.calls], ["3 Review"])

    def test_an_unknown_field_is_refused_and_not_sent(self):
        self.order(field="owner", value="x")
        tr = Fake()
        got = self.run_step(tr)
        self.assertEqual(tr.calls, [])
        self.assertEqual(got["exit"], 2)
        self.assertIn("owner", got["said"])

    def test_each_field_is_sent_once(self):
        self.order()
        self.order(field="release", value="v1.2")
        tr = Fake()
        self.run_step(tr)
        self.assertEqual(sorted(c[1]["payload"]["field"] for c in tr.calls), ["release", "status"])
        self.assertEqual({k: v["value"] for k, v in self.board().items()}, {"status": "2 Build", "release": "v1.2"})

    def test_replay_is_stable(self):
        self.order()
        self.run_step(Fake())
        before = self.board()
        gw = self.dume.Gateway(self.db, now=lambda: NOW, backup=False, catch_up=False)
        try:
            rows = [r[0] for r in gw.con.execute("SELECT body FROM event_log ORDER BY id")]
        finally:
            gw.close()
        self.assertEqual(len(rows), 3)
        tr = Fake()
        self.run_step(tr)
        self.assertEqual((tr.calls, self.board()), ([], before))


class ItemId(D7):
    """The project item id comes from the order and only from the order: never from the ticket number."""

    def test_an_order_without_item_id_sends_nothing_and_records_nothing(self):
        self.order(item=None)
        tr = Fake()
        got = self.run_step(tr)
        self.assertEqual(tr.calls, [])
        self.assertIsNone(self.board())
        self.assertEqual(got["exit"], 2)

    def test_the_step_line_names_the_ticket_in_the_no_item_id_text(self):
        self.order(item=None)
        got = self.run_step(Fake())
        self.assertIn("not mirrored: no item_id for 1", got["said"])

    def test_an_empty_item_id_is_refused_too(self):
        self.order(item="")
        tr = Fake()
        self.run_step(tr)
        self.assertEqual(tr.calls, [])
        self.assertIsNone(self.board())

    def test_an_order_with_item_id_sends_exactly_that_item_id_and_records(self):
        self.order(item="PVTI_abc123")
        tr = Fake()
        self.run_step(tr)
        self.assertEqual(len(tr.calls), 1)
        self.assertEqual(tr.calls[0][1]["payload"]["item_id"], "PVTI_abc123")
        self.assertEqual(self.board()["status"]["value"], "2 Build")

    def test_the_item_id_is_never_the_ticket_number(self):
        self.put("4242", "TICKET_CREATED", stage=0, title="t")
        self.order(ticket="4242", item=None)
        self.order(ticket="4242", field="release", value="v1.2", item="PVTI_zz9")
        tr = Fake()
        self.run_step(tr)
        self.assertEqual([c[1]["payload"]["item_id"] for c in tr.calls], ["PVTI_zz9"])
        self.assertNotIn("4242", [c[1]["payload"]["item_id"] for c in tr.calls])


class Recording(D7):
    """Survivors of the read of ddf460e0: how a send is recorded."""

    def test_a_send_the_ledger_already_holds_is_counted_sent_and_never_called_not_recorded(self):
        self.order()
        self.run_step(Fake(ts=T0 + 500))                       # status "2 Build" recorded at T0+500
        self.order(value="3 Review")
        self.run_step(Fake(ts=T0 + 900))                       # state is now "3 Review"
        self.order(value="2 Build")                            # a newer order for the first value again: the same reply time gives the same event
        got = self.run_step(Fake(ts=T0 + 500))
        self.assertEqual(got["sent"], 1)
        self.assertEqual(got["exit"], 0, got)
        self.assertNotIn("not recorded", got.get("said", ""))

    def test_two_values_for_the_same_ticket_field_and_reply_time_are_two_events(self):
        self.order()
        self.run_step(Fake(ts=T0 + 500))
        self.order(value="3 Review")
        got = self.run_step(Fake(ts=T0 + 500))                 # the same whole second: only the value tells the two events apart
        self.assertEqual(got["exit"], 0, got)
        from bifrost import sweep
        con = sweep.open_read_only(self.db)
        try:
            kinds = [r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = '1' AND kind = 'BOARD_MIRRORED'")]
        finally:
            con.close()
        self.assertEqual(len(kinds), 2)                        # both are in the log
        self.assertEqual(self.board()["status"]["value"], "3 Review")      # equal times: the later recorded one is kept
        tr = Fake(ts=T0 + 500)
        self.assertEqual(self.run_step(tr)["sent"], 0)         # so the next run has nothing to send
        self.assertEqual(tr.calls, [])


class ItemIdFormat(D7):
    """A project item id is PVTI_ and then letters, digits, - or _; anything else is not sent."""

    def test_an_item_id_that_is_not_a_project_item_id_is_not_sent_and_names_the_ticket(self):
        for bad in ("1", "4242", "PVT_abc", "pvti_abc", "PVTI_", "PVTI_a b", "PVTI_a/b", " PVTI_abc", "I_kwDOabc"):
            with self.subTest(item=bad):
                self.order(item=bad)
                tr = Fake()
                got = self.run_step(tr)
                self.assertEqual(tr.calls, [])
                self.assertEqual(got["exit"], 2)
                self.assertIn("not mirrored: item_id is not a project item id (PVTI_...) for 1", got["said"])
                self.assertIsNone(self.board())

    def test_a_well_formed_project_item_id_is_sent(self):
        for good in ("PVTI_a", "PVTI_lADOA-bC_9"):
            with self.subTest(item=good):
                self.order(item=good, value=good)
                tr = Fake()
                self.run_step(tr)
                self.assertEqual([c[1]["payload"]["item_id"] for c in tr.calls], [good])


if __name__ == "__main__":
    unittest.main()
