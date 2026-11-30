"""pickup_path --kv: the decision is the pure kv_decide over rows = {ticket: row dict} and the input data dicts: stage and the stage 2-4 tickets by name, the event facts (ready hash, entry-check head) NOT CHECKED. No store here."""
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import pickup_path  # noqa: E402

HEAD_SHA = "a" * 40
QUOTE = "pick up 1 (30-11-2026 10:00)"
PICKUP = pickup_path.kv_pickup(QUOTE, now=0)


def rows(stages):
    return {k: {"row": int(k), "stage": s} for k, s in stages.items()}


def go(r, tickets, **data):
    """-> the run_kv shape {"rows": [...]} from the pure decision."""
    return {"head": HEAD_SHA, "rows": pickup_path.kv_decide(r, tickets, HEAD_SHA, PICKUP, data)}


class KvPickup(unittest.TestCase):
    def test_stage_one_ticket_gets_the_check_and_the_ready_hash_is_not_checked(self):
        out = go(rows({"1": 1}), ["1"], queue=["1"], claims={"1": ["x"]}, deps={"1": []}, files={"1": ["a.py"]}, bodies={"1": "body"}, stamps={"1": "current"}, adds={"1": []}, on_main=[])
        row = out["rows"][0]
        self.assertIsNone(row["facts"]["five_hash"]["ready"])
        self.assertEqual(row["check"]["result"], "fail")
        self.assertTrue(any(x["check"] == "five_hash" or "hash" in x["check"] for x in row["check"]["failing"]))
        self.assertIn("NOT CHECKED: the KV row has no ready_hash", str(row))
        self.assertNotIn("branch", row)

    def test_ready_hash_override_file_is_the_inputs_not_the_kv(self):
        out = go(rows({"1": 1}), ["1"], ready_hash={"1": "h"})
        self.assertEqual(out["rows"][0]["facts"]["five_hash"]["ready"], "h")

    def test_ready_hash_of_the_row_is_read(self):
        r = {"1": {"stage": 1, "ready_hash": "rowhash"}}
        self.assertEqual(go(r, ["1"])["rows"][0]["facts"]["five_hash"]["ready"], "rowhash")

    def test_kv7_reads_as_engine_5_not_1(self):
        out = go(rows({"1": 7, "2": 8}), ["1", "2"])
        self.assertEqual(out["rows"][0]["stage"], 5)
        self.assertEqual(out["rows"][1]["stage"], 6)
        self.assertIn("not 1", out["rows"][0]["skipped"])

    def test_provisional_stage_is_named(self):
        out = go(rows({"1": 3, "2": 6}), ["1", "2"])
        self.assertIn("provisional", out["rows"][0]["skipped"])
        self.assertIn("provisional", out["rows"][1]["skipped"])
        self.assertEqual((out["rows"][0]["stage"], out["rows"][1]["stage"]), (3, 4))

    def test_missing_row_is_not_checked(self):
        out = go(rows({"1": 1}), ["99"])
        self.assertIn("no row in the KV", out["rows"][0]["skipped"])

    def test_stage_two_cannot_resume_the_head_is_not_checked(self):
        out = go(rows({"1": 2}), ["1"])
        self.assertIn("NOT CHECKED: the KV row has no entry_head", out["rows"][0]["skipped"])

    def test_stage_two_with_an_entry_head_resumes_with_a_dry_note(self):
        out = go({"1": {"stage": 2, "entry_head": "b" * 40}}, ["1"])
        r = out["rows"][0]
        self.assertEqual((r["action"], r["head"]), ("resume", "b" * 40))
        self.assertIn("dry run", r["note"])

    def test_busy_tickets_are_the_engine_stage_2_to_4_rows_of_the_kv(self):
        r = rows({"1": 1, "2": 2, "3": 5, "4": 7})      # KV 5 -> engine 3 (provisional), KV 7 -> engine 5
        out = go(r, ["1"], queue=["1"], files={"1": ["a"], "2": ["a"], "3": ["b"], "4": ["a"]})
        busy = out["rows"][0]["facts"]["busy"]
        self.assertEqual(sorted((b["ticket"], b["stage"]) for b in busy), [("2", 2), ("3", 3)])
        self.assertTrue(any("clash" in x["check"] or x["check"] == "file_clash" for x in out["rows"][0]["check"]["failing"]))

    def test_decide_does_not_change_its_input_rows(self):
        r = rows({"1": 1, "2": 7})
        before = {t: dict(x) for t, x in r.items()}
        go(r, ["1", "2"], queue=["1"])
        self.assertEqual(r, before)      # never writing the real KV without --apply is the live check (live_kv/check_reads.py)

    def test_exit_code_is_2_when_anything_is_not_checked(self):
        self.assertEqual(pickup_path.kv_exit(go(rows({"1": 1}), ["1"])), 2)

    def test_exit_code_is_0_when_every_ticket_passes_or_resumes(self):
        self.assertEqual(pickup_path.kv_exit({"rows": [{"check": {"result": "pass"}}, {"resumed": "x"}]}), 0)
        self.assertEqual(pickup_path.kv_exit({"rows": [{"check": {"result": "fail"}}]}), 1)

    def test_a_blank_quote_is_refused(self):
        with self.assertRaises(ValueError):
            pickup_path.kv_pickup("  ")

    def test_cli_kv_says_live_kv_not_wired_and_exits_2(self):
        def refuse(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test")
        saved, kv_ledger.open_live = kv_ledger.open_live, refuse
        try:
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = pickup_path.main(["1", "--kv", "--quote", "q"])
        finally:
            kv_ledger.open_live = saved
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: live KV not reachable", out.getvalue() + err.getvalue())


if __name__ == "__main__":
    unittest.main()
