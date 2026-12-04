"""P0 C11 killer round: tests for the survivors of the first mutation sweep of test_p0_c11_loud_hourly.py (malformed board and entries, the skip set, board_only, the Release label, the stale-order query, the BOARD_ALERT filter and detail, and tools/drift_hourly.py). Fakes only."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import drift_hourly as dh  # noqa: E402
from bifrost import db, drift, ledger  # noqa: E402
from bifrost.board_queue import queue_move  # noqa: E402
from tests.p0_helpers import env, mem, move, orders  # noqa: E402

OK1 = {"T1": {"status": "1 Ready for Build", "release": None}}


def ledger_with(upto=2, ticket="T1"):
    con = mem()
    for n in range(upto):
        move(con, ticket, n)
    return con


def released(con, ticket, tag):
    for n in range(6):
        move(con, ticket, n)
    ledger.submit(con, env(ticket, 6, "RELEASE_CHECK_PASSED", evidence=tag), writer="Builder")


def put(con, ticket, kind, key, ts, status="pending", payload=None):
    ledger.outbox_put(con, ticket, kind, payload or {"field": "status", "value": "x"}, key, ts)
    con.execute("UPDATE outbox SET status = ? WHERE idem_key = ?", (status, key))


class QueueMovePayload(unittest.TestCase):
    def test_the_alert_record_is_exact(self):
        con = mem()
        queue_move(con, "T9", 3, None, 99, "Odd", 500)
        r = con.execute("SELECT ticket, kind, payload, idem_key, created_ts FROM outbox").fetchall()
        self.assertEqual(len(r), 1)
        self.assertEqual((r[0]["ticket"], r[0]["kind"], r[0]["idem_key"], r[0]["created_ts"]), ("T9", "BOARD_ALERT", "BOARD_ALERT:T9:status:seq3", 500))
        self.assertEqual(json.loads(r[0]["payload"]), {"field": "status", "seq": 3, "why": "no board Status text for stage 99 sub_state 'Odd'"})

    def test_two_moves_to_unknown_stages_are_two_alerts_with_their_own_seq(self):
        con = mem()
        queue_move(con, "T9", 3, None, 99, None, 500)
        queue_move(con, "T9", 4, None, 98, None, 501)
        self.assertEqual([k for _, _, k in orders(con, "BOARD_ALERT")], ["BOARD_ALERT:T9:status:seq3", "BOARD_ALERT:T9:status:seq4"])
        self.assertEqual([p["seq"] for _, p, _ in orders(con, "BOARD_ALERT")], [3, 4])
        self.assertIn("98", orders(con, "BOARD_ALERT")[1][1]["why"])

    def test_a_changed_known_status_queues_a_set_and_returns_true(self):
        con = mem()
        self.assertIs(queue_move(con, "T1", 2, "1 Ready for Build", 2, None, 500), True)
        self.assertEqual(orders(con), [("T1", {"field": "status", "value": "2 Build"}, "BOARD_SET:T1:status:seq2")])
        self.assertEqual(orders(con, "BOARD_ALERT"), [])

    def test_the_same_known_move_twice_is_false_the_second_time(self):
        con = mem()
        self.assertIs(queue_move(con, "T1", 2, "1 Ready for Build", 2, None, 500), True)
        self.assertIs(queue_move(con, "T1", 2, "1 Ready for Build", 2, None, 501), False)
        self.assertEqual(len(orders(con)), 1)

    def test_a_rework_move_uses_the_rework_text(self):
        con = mem()
        self.assertIs(queue_move(con, "T1", 5, "3 QA", 3, "Rework", 500), True)
        self.assertEqual(orders(con)[0][1]["value"], "4 Rework")


class HourlyBoardShape(unittest.TestCase):
    def test_a_board_that_is_not_a_dict_is_not_checked_with_both_reasons(self):
        out = drift.run_hourly(ledger_with(), [1, 2], 2000)
        self.assertEqual(out["board"], "not checked")
        self.assertEqual(out["not_checked"], [{"item": "board", "why": "the board read is not a dict"}, {"item": "board", "why": "the board could not be read"}])
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_a_board_that_is_none_has_the_exact_reason(self):
        out = drift.run_hourly(ledger_with(), None, 2000)
        self.assertEqual(out["not_checked"], [{"item": "board", "why": "the board could not be read"}])

    def test_an_entry_that_is_not_a_dict_is_listed_and_skipped(self):
        con = ledger_with()
        out = drift.run_hourly(con, {"T1": "0 Backlog"}, 2000)
        self.assertEqual(out["not_checked"], [{"item": "T1", "why": "the board entry has no status text"}])
        self.assertEqual((out["board"], out["diffs"], out["alerts"]), ("checked", [], []))

    def test_an_entry_with_a_status_that_is_not_text_is_listed_and_skipped(self):
        out = drift.run_hourly(ledger_with(), {"T1": {"status": 5, "release": None}}, 2000)
        self.assertEqual(out["not_checked"], [{"item": "T1", "why": "the board entry has no status text"}])
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_an_entry_without_a_release_key_is_listed_and_skipped_even_when_its_status_differs(self):
        out = drift.run_hourly(ledger_with(), {"T1": {"status": "0 Backlog"}}, 2000)
        self.assertEqual(out["not_checked"], [{"item": "T1", "why": "the board entry has no readable Release"}])
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_an_entry_with_a_release_that_is_not_text_is_listed_and_skipped(self):
        out = drift.run_hourly(ledger_with(), {"T1": {"status": "0 Backlog", "release": 7}}, 2000)
        self.assertEqual(out["not_checked"], [{"item": "T1", "why": "the board entry has no readable Release"}])
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_a_bad_entry_does_not_hide_a_good_one(self):
        con = ledger_with()
        for n in range(2):
            move(con, "T2", n)
        out = drift.run_hourly(con, {"T1": "junk", "T2": {"status": "0 Backlog", "release": None}}, 2000)
        self.assertEqual([d["ticket"] for d in out["diffs"]], ["T2"])
        self.assertEqual([x["item"] for x in out["not_checked"]], ["T1"])
        self.assertEqual(len(out["alerts"]), 1)

    def test_a_ledger_ticket_in_an_unknown_stage_is_not_checked_and_not_a_diff(self):
        con = ledger_with()
        con.execute("UPDATE ticket_state SET stage = 7")
        out = drift.run_hourly(con, OK1, 2000)
        self.assertEqual(out["not_checked"], [{"item": "T1", "why": "unknown stage 7 in ticket_state"}])
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_a_released_ticket_with_no_readable_tag_is_not_checked_and_not_a_diff(self):
        con = mem()
        for n in range(7):
            move(con, "T1", n)
        out = drift.run_hourly(con, {"T1": {"status": "6 Released", "release": "v1"}}, 2000)
        self.assertEqual(out["not_checked"], [{"item": "T1", "why": "no release tag in the ticket's release events"}])
        self.assertEqual((out["diffs"], out["alerts"]), ([], []))

    def test_a_board_only_ticket_is_listed_but_gives_no_alert(self):
        con = ledger_with()
        out = drift.run_hourly(con, {**OK1, "T7": {"status": "2 Build", "release": None}}, 2000)
        self.assertEqual(out["diffs"], [{"ticket": "T7", "ledger": None, "board": "2 Build", "kind": "board_only"}])
        self.assertEqual(out["alerts"], [])

    def test_a_ledger_ticket_missing_from_the_board_is_an_alert(self):
        out = drift.run_hourly(ledger_with(), {}, 2000)
        self.assertEqual([d["kind"] for d in out["diffs"]], ["fix"])
        self.assertEqual(out["diffs"][0]["board"], None)
        self.assertEqual(out["alerts"][0]["why"], "board differs from ledger: ticket T1 Status board None ledger '1 Ready for Build'")


class HourlyAlertText(unittest.TestCase):
    def test_a_status_difference_has_the_exact_text_and_target(self):
        out = drift.run_hourly(ledger_with(), {"T1": {"status": "0 Backlog", "release": None}}, 2000)
        self.assertEqual(out["alerts"], [{"to": ["Wanda"], "why": "board differs from ledger: ticket T1 Status board '0 Backlog' ledger '1 Ready for Build'"}])

    def test_a_release_difference_is_labelled_Release_with_board_then_ledger(self):
        con = mem()
        released(con, "T1", "v1.2")
        out = drift.run_hourly(con, {"T1": {"status": "6 Released", "release": "v1.3"}}, 2000)
        self.assertEqual([d["kind"] for d in out["diffs"]], ["release_fix"])
        self.assertEqual(out["alerts"], [{"to": ["Wanda"], "why": "board differs from ledger: ticket T1 Release board '1.3' ledger '1.2'"}])

    def test_a_release_that_matches_after_dropping_the_v_is_quiet(self):
        con = mem()
        released(con, "T1", "v1.2")
        out = drift.run_hourly(con, {"T1": {"status": "6 Released", "release": "1.2"}}, 2000)
        self.assertEqual((out["diffs"], out["alerts"], out["not_checked"]), ([], [], []))

    def test_the_target_list_is_a_copy(self):
        out = drift.run_hourly(ledger_with(), {"T1": {"status": "0 Backlog", "release": None}}, 2000)
        out["alerts"][0]["to"].append("X")
        self.assertEqual(drift.ALERT_TO, ["Wanda"])


class HourlyStale(unittest.TestCase):
    def test_the_stale_list_is_exact_and_in_order(self):
        con = mem()
        put(con, "T1", "BOARD_SET", "k1", 100)
        put(con, "T2", "BOARD_SET", "k2", 5000)
        out = drift.run_hourly(con, {}, 9000)
        self.assertEqual(out["stale"], [{"ticket": "T1", "idem_key": "k1", "age": 8900}, {"ticket": "T2", "idem_key": "k2", "age": 4000}])

    def test_the_stale_alert_counts_names_the_first_and_gives_the_largest_age(self):
        con = mem()
        put(con, "T1", "BOARD_SET", "k1", 5000)      # first by id, the younger
        put(con, "T2", "BOARD_SET", "k2", 100)       # second by id, the older
        al = [a for a in drift.run_hourly(con, {}, 9000)["alerts"] if "older than an hour" in a["why"]]
        self.assertEqual(al, [{"to": ["Wanda"], "why": "2 BOARD_SET order(s) pending older than an hour (oldest: T1, 8900s)"}])

    def test_the_boundary_is_strict(self):
        con = mem()
        put(con, "T1", "BOARD_SET", "k1", 100)
        self.assertEqual(drift.run_hourly(con, {}, 3700)["stale"], [])
        self.assertEqual(len(drift.run_hourly(con, {}, 3701)["stale"]), 1)

    def test_a_custom_stale_after_is_used(self):
        con = mem()
        put(con, "T1", "BOARD_SET", "k1", 100)
        self.assertEqual(len(drift.run_hourly(con, {}, 200, stale_after=50)["stale"]), 1)
        self.assertEqual(drift.run_hourly(con, {}, 200, stale_after=500)["stale"], [])

    def test_only_a_pending_status_is_stale(self):
        con = mem()
        for i, st in enumerate(("sent", "failed")):
            put(con, "T%d" % i, "BOARD_SET", "k%d" % i, 1, status=st)
        out = drift.run_hourly(con, {}, 99999)
        self.assertEqual((out["stale"], out["alerts"]), ([], []))

    def test_only_a_board_set_is_stale(self):
        con = mem()
        put(con, "T1", "BOARD_ALERT", "k1", 1, status="sent")
        put(con, "T2", "SOMETHING_ELSE", "k2", 1)
        self.assertEqual(drift.run_hourly(con, {}, 99999)["stale"], [])

    def test_a_pending_board_alert_alone_is_not_a_stale_set(self):
        con = mem()
        put(con, "T1", "BOARD_ALERT", "k1", 1, payload={"field": "status", "why": "w"})
        out = drift.run_hourly(con, {}, 99999)
        self.assertEqual(out["stale"], [])
        self.assertEqual(len(out["alerts"]), 1)


class HourlyBoardAlert(unittest.TestCase):
    def test_a_pending_board_alert_has_the_detail_and_the_target(self):
        con = mem()
        queue_move(con, "T9", 3, None, 99, None, 10)
        out = drift.run_hourly(con, {}, 20)
        self.assertEqual(out["alerts"], [{"to": ["Wanda"], "why": "unknown Status for ticket T9: no board Status text for stage 99 sub_state None"}])

    def test_a_sent_board_alert_is_not_told_again(self):
        con = mem()
        queue_move(con, "T9", 3, None, 99, None, 10)
        con.execute("UPDATE outbox SET status = 'sent'")
        self.assertEqual(drift.run_hourly(con, {}, 20)["alerts"], [])

    def test_a_board_set_is_not_told_as_an_unknown_status(self):
        con = ledger_with()
        out = drift.run_hourly(con, OK1, 20)
        self.assertEqual(out["alerts"], [])

    def test_two_pending_board_alerts_are_told_in_order(self):
        con = mem()
        queue_move(con, "T8", 1, None, 98, None, 10)
        queue_move(con, "T9", 2, None, 99, None, 11)
        why = [a["why"] for a in drift.run_hourly(con, {}, 20)["alerts"]]
        self.assertEqual([w.split(":")[0] for w in why], ["unknown Status for ticket T8", "unknown Status for ticket T9"])


class HourlyToolSurvivors(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.db, self.board = os.path.join(d.name, "l.db"), os.path.join(d.name, "b.json")
        con = db.migrate(db.connect(self.db))
        for n in range(2):
            move(con, "1", n)
        con.close()

    def write_board(self, status="1 Ready for Build"):
        Path(self.board).write_text(json.dumps([{"type": "Issue", "status": status, "release": None, "content": {"repository": "insyncalan/clark-plan", "number": 1}}]))

    def run_main(self, argv, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dh.main(argv, **kw)
        return code, out.getvalue()

    @staticmethod
    def stamp(now):
        return datetime.datetime.fromtimestamp(now, dh.DUBAI).strftime("%Y-%m-%d %H:%M")

    def test_a_missing_ledger_has_the_exact_line_and_exit_2(self):
        self.write_board()
        code, text = self.run_main(["--db", self.db + ".none", "--board-json", self.board], clock=lambda: 100)
        self.assertEqual((code, text), (2, "drift_hourly %s not_checked (the ledger file is not there)\n" % self.stamp(100)))

    def test_a_directory_as_ledger_is_not_there(self):
        code, text = self.run_main(["--db", self.dir, "--board-json", self.board], clock=lambda: 100)
        self.assertEqual(code, 2)
        self.assertIn("the ledger file is not there", text)

    def test_the_board_is_not_read_when_the_ledger_is_missing(self):
        calls = []
        self.run_main(["--db", self.db + ".none"], read_board=lambda t: calls.append(t), clock=lambda: 100)
        self.assertEqual(calls, [])

    def test_a_board_that_cannot_be_read_is_exit_2_with_its_line(self):
        calls = []
        code, text = self.run_main(["--db", self.db], read_board=lambda t: calls.append(t), clock=lambda: 100)
        self.assertEqual((code, text), (2, "drift_hourly %s not_checked (the board could not be read)\n" % self.stamp(100)))
        self.assertEqual(calls, [datetime.datetime.fromtimestamp(100, dh.DUBAI)])

    def test_the_injected_reader_is_used_when_there_is_no_board_json(self):
        code, text = self.run_main(["--db", self.db], read_board=lambda t: {"1": {"status": "1 Ready for Build", "release": None}}, clock=lambda: 100)
        self.assertEqual(code, 0)
        self.assertIn("board=checked diffs=0", text)

    def test_the_board_json_wins_over_the_reader(self):
        self.write_board("0 Backlog")
        code, text = self.run_main(["--db", self.db, "--board-json", self.board], read_board=lambda t: {"1": {"status": "1 Ready for Build", "release": None}}, clock=lambda: 100)
        self.assertEqual(code, 1)
        self.assertIn("diffs=1", text)

    def test_the_summary_line_and_the_alert_line_are_exact(self):
        self.write_board("0 Backlog")
        code, text = self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 100)
        self.assertEqual(code, 1)
        self.assertEqual(text.splitlines(), [
            "drift_hourly %s board=checked diffs=1 stale=0 alerts=1 not_checked=0" % self.stamp(100),
            "ALERT to=Wanda board differs from ledger: ticket 1 Status board '0 Backlog' ledger '1 Ready for Build'"])

    def test_a_board_that_is_not_a_dict_prints_board_not_checked_with_an_underscore(self):
        code, text = self.run_main(["--db", self.db], read_board=lambda t: [], clock=lambda: 100)
        self.assertEqual(text, "drift_hourly %s board=not_checked diffs=0 stale=0 alerts=0 not_checked=2\n" % self.stamp(100))

    def test_a_board_that_is_not_a_dict_exits_2_not_checked_never_0(self):
        code, text = self.run_main(["--db", self.db], read_board=lambda t: [], clock=lambda: 100)
        self.assertEqual(code, 2)

    def test_a_clean_run_prints_one_line_only(self):
        self.write_board()
        code, text = self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 100)
        self.assertEqual((code, text), (0, "drift_hourly %s board=checked diffs=0 stale=0 alerts=0 not_checked=0\n" % self.stamp(100)))

    def test_the_clock_crossing_the_hour_line_turns_clean_into_alert(self):
        self.write_board()      # the orders were created at ts=1
        code, text = self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 1 + 3600)
        self.assertEqual(code, 0)
        code, text = self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 1 + 3601)
        self.assertEqual(code, 1)
        self.assertEqual(text.splitlines()[0], "drift_hourly %s board=checked diffs=0 stale=2 alerts=1 not_checked=0" % self.stamp(3602))
        self.assertEqual(text.splitlines()[1], "ALERT to=Wanda 2 BOARD_SET order(s) pending older than an hour (oldest: 1, 3601s)")

    def test_without_a_clock_the_real_time_is_used(self):
        self.write_board()
        code, text = self.run_main(["--db", self.db, "--board-json", self.board])
        self.assertEqual(code, 1)      # the orders are from 1970: stale
        self.assertIn("stale=2", text)
        self.assertTrue(text.startswith("drift_hourly 20"))

    def test_the_run_works_on_a_copy_not_on_the_ledger_file(self):
        self.write_board()
        seen = []
        real = dh.db.connect

        def spy(path, *a, **k):
            seen.append(path)
            return real(path, *a, **k)
        with mock.patch.object(dh.db, "connect", spy):
            self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 100)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(os.path.abspath(seen[0]), os.path.abspath(self.db))
        self.assertFalse(os.path.exists(seen[0]))      # the copy is gone after the run

    def test_a_corrupt_ledger_is_not_checked_exit_2(self):
        Path(self.db).write_bytes(b"this is not a sqlite file" * 100)
        self.write_board()
        code, text = self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 100)
        self.assertEqual(code, 2)
        self.assertTrue(text.startswith("drift_hourly %s not_checked (the ledger could not be used: " % self.stamp(100)))
        self.assertEqual(len(text.splitlines()), 1)

    def test_a_ledger_error_during_the_check_is_not_checked_exit_2(self):
        import sqlite3
        self.write_board()
        with mock.patch.object(dh.drift, "run_hourly", side_effect=sqlite3.OperationalError("boom")):
            code, text = self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 100)
        self.assertEqual((code, text), (2, "drift_hourly %s not_checked (the ledger could not be used: boom)\n" % self.stamp(100)))

    def test_an_error_that_is_not_sqlite_is_not_swallowed(self):
        self.write_board()
        with mock.patch.object(dh.drift, "run_hourly", side_effect=KeyError("x")):
            with self.assertRaises(KeyError):
                self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 100)

    def test_the_connection_is_closed_and_the_ledger_is_byte_equal_after_a_stale_run(self):
        self.write_board("0 Backlog")
        before = Path(self.db).read_bytes()
        self.run_main(["--db", self.db, "--board-json", self.board], clock=lambda: 99999)
        self.assertEqual(Path(self.db).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
