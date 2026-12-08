"""Hawkeye: the queue rows skipped while finding the top, with their reasons, are on the pickup REPORT ROW (`queue_skipped`, never the string key `skipped`) and in one report line.
Queue 1,2,3; row 1 fails its own gate (file clash with the stage 3 ticket 9); 2 and 3 pass. The --kv path (kv_decide, kv_run) and the sqlite path."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402
from tests.test_entry_facts_queue_rows import data, kvrows, HEAD  # noqa: E402
from tests.test_w5_1c_pickup_path import BODY, QUOTE, facts_files  # noqa: E402
from bifrost import db, ledger  # noqa: E402
from bifrost.ready import five_items_hash  # noqa: E402


class Report(unittest.TestCase):
    PICKUP = pickup_path.kv_pickup("go", now=0)

    def setUp(self):
        self.r = kvrows({"1": 1, "2": 1, "3": 1, "9": 3})
        self.d = data(["1", "2", "3"], {"1": ["a.py"], "2": ["z.py"], "3": ["y.py"], "9": ["a.py"]})

    def decide(self, tickets, r=None, d=None, **kw):
        return pickup_path.kv_decide(r or self.r, tickets, HEAD, self.PICKUP, d or self.d, **kw)

    def test_the_row_of_ticket_3_names_the_skipped_row_1_with_its_why(self):
        row = self.decide(["3"])[0]
        qs = row["queue_skipped"]
        self.assertEqual([x["ticket"] for x in qs], ["1"])
        self.assertEqual([x["check"] for x in qs[0]["failing"]], ["file_clash"])
        self.assertTrue(all(x["why"] for x in qs[0]["failing"]))
        self.assertEqual(row["check"]["skipped"], qs)
        self.assertEqual(row["facts"]["queue_top"], "1")      # the old fact stays
        self.assertIn("the top of the queue is 2, not this ticket", [x["why"] for x in row["check"]["failing"]])
        self.assertNotIsInstance(row.get("skipped"), list)      # the string key is not reused

    def test_the_row_of_ticket_1_has_an_empty_list_and_still_fails_with_its_reason(self):
        row = self.decide(["1"])[0]
        self.assertEqual(row["queue_skipped"], [])
        self.assertEqual(row["action"], "skip")
        self.assertIn("file_clash", row["skipped"])
        self.assertIsInstance(row["skipped"], str)

    def test_the_passing_ticket_2_has_the_key_with_row_1_in_it(self):
        row = self.decide(["2"])[0]
        self.assertEqual((row["action"], [x["ticket"] for x in row["queue_skipped"]]), ("pick", ["1"]))

    def test_a_row_whose_kv_key_failed_to_read_is_never_in_queue_skipped_and_the_top_is_undecided(self):
        r = kvrows({"2": 1, "9": 3})      # the key of ticket 1 failed to read
        row = self.decide(["2"], r=r, failed=["1"])[0]
        self.assertEqual(row["queue_skipped"], [])
        why = [x["why"] for x in row["check"]["failing"] if x["check"] == "file_clash"]      # row 2200: 1 is skipped (not in queue_skipped); its files are unreadable = a clash
        self.assertTrue(why and "skipped row 1" in why[0], why)

    def test_a_row_planned_earlier_in_the_run_is_left_out_of_the_walk_so_not_in_queue_skipped(self):
        out = self.decide(["1", "3"])      # row 1 is planned (and fails) first: its failure is on its own row
        self.assertEqual((out[0]["queue_skipped"], out[1]["queue_skipped"]), ([], []))

    def test_a_row_with_no_entry_check_result_has_no_queue_skipped_key(self):
        row = self.decide(["9"])[0]      # stage 3: no entry check
        self.assertNotIn("queue_skipped", row)

    def test_the_report_line_and_the_kv_run_report(self):
        with tempfile.TemporaryDirectory() as d:
            inputs = {}
            for k, v in self.d.items():
                inputs[k] = os.path.join(d, k + ".json")
                json.dump(v, open(inputs[k], "w"))
            out = pickup_path.kv_run(self.r, [], ["3"], HEAD, "go", inputs, now=0)
        self.assertEqual(out["rows"][0]["queue_skipped"][0]["ticket"], "1")
        self.assertEqual(len(out["queue_lines"]), 1)
        self.assertTrue(out["queue_lines"][0].startswith("3: queue: skipped 1 (file_clash: "), out["queue_lines"])
        self.assertIsNone(pickup_path.queue_line([]))


class SqliteReport(unittest.TestCase):
    """The sqlite path (pickup_path.run / one, not kv_run): queue 1,2,3; ticket 9 is in stage 2 and holds a.py, so row 1 (a.py) fails its own gate."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        con = db.migrate(db.connect(self.path))
        for t in ("1", "2", "3", "9"):
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):
                self.assertEqual(ledger.submit(con, {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, i), "event": e, "actor": "dume", "role": "Dum-E", "ts": i})["status"], "accepted")
        self.assertEqual(ledger.submit(con, {"ticket": "9", "source": "gh", "source_id": "9-3", "event": {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, "actor": "dume", "role": "Dum-E", "ts": 3})["status"], "accepted")
        con.close()

    def run_tool(self, tickets):
        h = five_items_hash(BODY)
        ts = ("1", "2", "3")
        files = facts_files(self.d, queue=list(ts), claims={t: ["cap"] for t in ts}, deps={t: [] for t in ts},
                            files={"1": ["a.py"], "2": ["z.py"], "3": ["y.py"], "9": ["a.py"]}, bodies={t: BODY for t in ts}, ready_hash={t: h for t in ts},
                            stamps={t: "current" for t in ts}, adds={t: ["new%s.py" % t] for t in ts})
        return pickup_path.run(self.path, tickets, head=HEAD, quote=QUOTE, inputs=files, submit=False, now=1700000000)

    def test_the_sqlite_row_of_ticket_3_names_skipped_row_1_and_the_report_has_the_line(self):
        out = self.run_tool(["3"])
        qs = out["rows"][0]["queue_skipped"]
        self.assertEqual([x["ticket"] for x in qs], ["1"])
        self.assertEqual([x["check"] for x in qs[0]["failing"]], ["file_clash"])
        self.assertTrue(all(x["why"] for x in qs[0]["failing"]))
        self.assertEqual(len(out["queue_lines"]), 1)
        self.assertTrue(out["queue_lines"][0].startswith("3: queue: skipped 1 (file_clash: "), out["queue_lines"])

    def test_the_sqlite_row_of_ticket_1_has_an_empty_queue_skipped(self):
        out = self.run_tool(["1"])
        self.assertEqual(out["rows"][0]["queue_skipped"], [])
        self.assertEqual(out["queue_lines"], [])


if __name__ == "__main__":
    unittest.main()
