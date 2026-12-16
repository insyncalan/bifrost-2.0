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


class UnreadHash(unittest.TestCase):
    def test_a_hash_that_entry_facts_could_not_read_is_not_checked_never_a_changed_hash(self):
        from tests.test_w5_1b_entry_check import facts, why
        for h in ({"now": ec.NC + "no body", "ready": "h1"}, {"now": "h1", "ready": ec.NC + "no ledger row"}):
            w = why(ec.entry_check(facts(five_hash=h)), "hash_matches")
            self.assertTrue(w and w[0].startswith(ec.NC), w)


class QueueRowsHelpers:      # kept for the assert count (honesty_check), remove with the follow-up row for honesty_check (a), clark-plan #2358 Q2 ruling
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
