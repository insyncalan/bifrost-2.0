"""#1866: the fact gatherers build `queue_rows` (the facts of the queue rows ahead of the ticket, made by the same code as the ticket's own facts), so queue_order skips a row that fails its own gate.
entry_facts (board file with a `queue` list) and tools/pickup_path (--queue, sqlite and --kv). Stop at the first row that decides the top; a row that cannot be read is NOT CHECKED, never a pass and never skipped."""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import entry_check as ec, entry_facts as ef, ready  # noqa: E402
import pickup_path  # noqa: E402
from tests import test_entry_facts as tef  # noqa: E402
from tests.test_back_move import env  # noqa: E402
from bifrost import db, ledger  # noqa: E402

OK = "## Five items\nSize: S\nSplit: none\nRisk: none\nTest cases:\n" + "".join("%d. case %d | test: test_c%d\n" % (i, i, i) for i in range(1, 6))
CLASH = "Touches `engine/bifrost/a.py`.\n\n" + OK       # ticket 9 (stage 2) holds a.py
CLEAN = "Touches `engine/bifrost/z.py`.\n\n" + OK
H = ready.five_items_hash(OK)
PICK = {"type": "PICKUP_REQUESTED", "by": "Jarvis", "quote": "go (01-12-2026 02:00)", "actor": "relay", "time": "01-12-2026 02:00", "pr": None}


class QueueRows(unittest.TestCase):
    run_, facts = tef.Facts.run_, tef.Facts.facts      # the helpers only: the tests of Facts are not run again here

    def setUp(self):
        tef.Facts.setUp(self)
        con = db.connect(self.db)
        n = 100
        for t in ("1230", "1231", "1232", "1234"):
            for e in ({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": H}) + ((PICK,) if t == "1232" else ()):
                n += 1
                self.assertEqual(ledger.submit(con, env(e, "q%d" % n, n, t))["status"], "accepted")
        con.close()
        self.bodies = os.path.join(self.d, "bodies2.json")
        json.dump({"1230": CLASH, "1231": CLEAN, "1232": CLEAN, "1234": CLEAN, "7": "no files", "9": "touches `engine/bifrost/a.py`"}, open(self.bodies, "w"))
        self.stamps = os.path.join(self.d, "stamps.json")
        json.dump({t: H for t in ("1230", "1231", "1232", "1234")}, open(self.stamps, "w"))

    def board(self, queue, tickets=("1230", "1231", "1232", "1234")):
        p = os.path.join(self.d, "board.json")
        d = {"queue_top": queue[0], "tickets": {t: {"claim": {"owners": ["cap"]}} for t in tickets}}
        if queue is not None:
            d["queue"] = queue
        json.dump(d, open(p, "w"))
        return p

    def go(self, t, queue, **kw):
        self.run_(t, "--bodies", self.bodies, "--stamps", self.stamps, "--board-json", self.board(queue, **kw))
        return self.facts(t)

    def test_queue_rows_are_the_rows_ahead_in_order_up_to_the_ticket(self):
        f = self.go("1232", ["1230", "1232", "1234"])
        self.assertEqual([r["ticket"] for r in f["queue_rows"]], ["1230", "1232"])
        self.assertEqual(f["queue_top"], "1230")      # the old fact stays
        self.assertEqual([x["check"] for x in ec.entry_check(f["queue_rows"][0], _queue_gate=False)["failing"]], ["file_clash"])

    def test_rows_use_the_tickets_own_pickup_and_head_and_no_nested_summary(self):
        f = self.go("1232", ["1230", "1232"])
        r = f["queue_rows"][0]
        self.assertEqual((r["pickup"], r["head"]), (f["pickup"], f["head"]))
        self.assertNotIn("summary", r)
        self.assertNotIn("queue_rows", r)

    def test_the_walk_stops_at_the_first_passing_row(self):
        f = self.go("1232", ["1230", "1231", "1232", "1234"])
        self.assertEqual([r["ticket"] for r in f["queue_rows"]], ["1230", "1231"])      # 1232 and 1234 are never built
        self.assertEqual(ec.entry_check(f["queue_rows"][1], _queue_gate=False)["failing"], [])

    def test_an_unreadable_row_is_not_checked_and_stops_the_walk(self):
        json.dump({"1232": CLEAN}, open(self.bodies, "w"))      # no body for 1230: nothing of it can be read
        f = self.go("1232", ["1230", "1231", "1232"])
        self.assertEqual([r["ticket"] for r in f["queue_rows"]], ["1230", "1231", "1232"])      # row 2200: 1230 and 1231 have no body: both skipped, the walk ends at the ticket 1232
        got = ec.entry_check(f)
        self.assertEqual([u["ticket"] for u in got["unread_skipped"]], ["1230", "1231"])
        self.assertTrue(any(x.startswith(ec.NC + "queue row 1230 skipped") for x in got["not_checked_lines"]), got["not_checked_lines"])      # the skipped row is named

    def test_a_row_past_stage_1_is_not_a_queue_row(self):
        f = self.go("1232", ["9", "1230", "1232"])      # 9 is in stage 2
        self.assertEqual([r["ticket"] for r in f["queue_rows"]], ["1230", "1232"])

    def test_no_queue_in_the_board_or_the_ticket_not_in_it_keeps_queue_top_alone(self):
        p = self.board(["1230", "1232"])
        d = json.load(open(p))
        del d["queue"]
        json.dump(d, open(p, "w"))
        self.run_("1232", "--bodies", self.bodies, "--board-json", p)
        self.assertNotIn("queue_rows", self.facts("1232"))
        self.assertNotIn("queue_rows", self.go("1232", ["1230", "1234"]))

    def test_end_to_end_the_top_row_fails_the_clash_gate_and_the_next_ticket_passes_queue_order(self):
        f = self.go("1232", ["1230", "1232"])
        got = ec.entry_check(f)
        self.assertEqual([x for x in got["failing"] if x["check"] == "queue_order"], [])
        old = dict(f)
        del old["queue_rows"]      # without queue_rows the live gate still says 1230 is the top
        self.assertEqual([x["why"] for x in ec.entry_check(old)["failing"] if x["check"] == "queue_order"], ["the top of the queue is 1230, not this ticket"])

    def test_the_cost_is_local_only_no_github_and_one_git_pair_per_file_of_a_built_row(self):
        calls = []
        real = ef.git
        with mock.patch.object(ef, "git", side_effect=lambda *a: calls.append(a[1:]) or real(*a)):
            self.go("1232", ["1230", "1231", "1232", "1234"])
        shown = [c for c in calls if c[0] == "show"]
        self.assertTrue(all(c[1].startswith("origin/main:") for c in shown))
        self.assertEqual(len([c for c in calls if c[0] == "rev-parse"]), 3)      # 1230, 1231 and the ticket: the walk stopped at 1231, 1234 never built


class UnreadHash(unittest.TestCase):
    def test_a_hash_that_entry_facts_could_not_read_is_not_checked_never_a_changed_hash(self):
        from tests.test_w5_1b_entry_check import facts, why
        for h in ({"now": ec.NC + "no body", "ready": "h1"}, {"now": "h1", "ready": ec.NC + "no ledger row"}):
            w = why(ec.entry_check(facts(five_hash=h)), "hash_matches")
            self.assertTrue(w and w[0].startswith(ec.NC), w)


# --- tools/pickup_path (the live pickup) -----------------------------------------------------------------------------------------------------------
HEAD = "c" * 40


def kvrows(stages):
    return {k: {"row": int(k), "stage": s, "stage_numbering": 2, "ready_hash": H} for k, s in stages.items()}


def data(queue, files, **more):
    d = {"queue": queue, "claims": {t: ["cap"] for t in files}, "deps": {t: [] for t in files}, "files": files, "bodies": {t: OK for t in files},
         "stamps": {t: "current" for t in files}, "adds": {t: [] for t in files}, "on_main": []}
    d.update(more)
    return d


class PickupPath(unittest.TestCase):
    PICKUP = pickup_path.kv_pickup("go", now=0)

    def decide(self, tickets, r, d, **kw):
        return pickup_path.kv_decide(r, tickets, HEAD, self.PICKUP, d, **kw)

    def test_kv_the_top_row_fails_the_clash_gate_and_the_next_ticket_passes_queue_order(self):
        r = kvrows({"1": 1, "2": 1, "9": 3})
        d = data(["1", "2"], {"1": ["a.py"], "2": ["z.py"], "9": ["a.py"]})
        row = self.decide(["2"], r, d)[0]
        self.assertEqual([x["ticket"] for x in row["facts"]["queue_rows"]], ["1", "2"])
        self.assertEqual(row["facts"]["queue_top"], "1")
        self.assertEqual((row["action"], row["check"]["result"]), ("pick", "pass"))

    def test_kv_the_blocked_top_row_itself_still_fails_and_is_not_picked(self):
        r = kvrows({"1": 1, "2": 1, "9": 3})
        d = data(["1", "2"], {"1": ["a.py"], "2": ["z.py"], "9": ["a.py"]})
        row = self.decide(["1"], r, d)[0]
        self.assertEqual((row["action"], [x["check"] for x in row["check"]["failing"]]), ("skip", ["file_clash"]))

    def test_kv_stops_at_the_first_passing_row(self):
        r = kvrows({"1": 1, "2": 1, "3": 1, "4": 1})
        d = data(["1", "2", "3", "4"], {t: ["f%s.py" % t] for t in "1234"})
        row = self.decide(["3"], r, d)[0]
        self.assertEqual([x["ticket"] for x in row["facts"]["queue_rows"]], ["1"])
        self.assertIn("the top of the queue is 1, not this ticket", [x["why"] for x in row["check"]["failing"]])

    def test_kv_an_unreadable_row_is_not_checked_not_skipped(self):
        r = kvrows({"2": 1})      # the key of ticket 1 failed to read
        d = data(["1", "2"], {"2": ["z.py"]})
        row = self.decide(["2"], r, d, failed=["1"])[0]
        why = [x["why"] for x in row["check"]["failing"] if x["check"] == "file_clash"]      # row 2200: 1 is skipped; its files are unreadable = a clash, so 2 is not picked
        self.assertTrue(why and "skipped row 1" in why[0], why)
        self.assertEqual(row["action"], "skip")
        self.assertIn("NOT CHECKED: queue top: read of ticket 1 failed", row["not_checked"])

    def test_kv_a_row_with_no_files_input_is_not_checked_not_skipped(self):
        r = kvrows({"1": 1, "2": 1})
        d = data(["1", "2"], {"2": ["z.py"]})      # nothing known of row 1
        why = [x["why"] for x in self.decide(["2"], r, d)[0]["check"]["failing"] if x["check"] == "file_clash"]      # row 2200: 1 is skipped; its files are unreadable = a clash
        self.assertTrue(why and "skipped row 1" in why[0], why)

    def test_kv_a_planned_row_is_left_out_of_the_walk_and_no_queue_leaves_queue_top(self):
        r = kvrows({"1": 1, "2": 1})
        d = data(["1", "2"], {"1": ["a.py"], "2": ["z.py"]})
        out = self.decide(["1", "2"], r, d)
        self.assertEqual([x["ticket"] for x in out[1]["facts"]["queue_rows"]], ["2"])      # 1 was planned before it
        self.assertNotIn("queue_rows", self.decide(["2"], r, dict(d, queue=None))[0]["facts"])


if __name__ == "__main__":
    unittest.main()
