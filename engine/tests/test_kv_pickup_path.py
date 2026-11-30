"""pickup_path --kv: stage and the stage 2-4 tickets come from the KV by name, the event facts (ready hash, entry-check head) are NOT CHECKED, nothing is written."""
import asyncio
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tower-ref"))
import fake_kv  # noqa: E402
import ledger_guard  # noqa: E402
from bifrost import kv_ledger  # noqa: E402


def make_kvl(stages):
    b = fake_kv.FakeKV()
    loop = asyncio.new_event_loop()
    for k, s in stages.items():
        loop.run_until_complete(b.put(k, json.dumps({"row": int(k), "stage": s}).encode()))
    loop.close()
    return kv_ledger.KVLedger(b, ledger_guard, by="t")


def snapshot(kvl):
    return {t: dict(r) for t, r in kvl.rows().items()}


sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402

HEAD_SHA = "a" * 40
QUOTE = "pick up 1 (30-11-2026 10:00)"


def go(kvl, tickets, tmp=None, **inputs):
    import tempfile
    d = tempfile.mkdtemp()
    paths = {}
    for k, v in inputs.items():
        p = os.path.join(d, k + ".json")
        with open(p, "w") as f:
            json.dump(v, f)
        paths[k] = p
    return pickup_path.run_kv(kvl, tickets, HEAD_SHA, QUOTE, paths)


class KvPickup(unittest.TestCase):
    def test_stage_one_ticket_gets_the_check_and_the_ready_hash_is_not_checked(self):
        kvl = make_kvl({"1": 1})
        out = go(kvl, ["1"], queue=["1"], claims={"1": ["x"]}, deps={"1": []}, files={"1": ["a.py"]}, bodies={"1": "body"}, stamps={"1": "current"}, adds={"1": []}, on_main=[])
        row = out["rows"][0]
        self.assertIsNone(row["facts"]["five_hash"]["ready"])
        self.assertEqual(row["check"]["result"], "fail")
        self.assertTrue(any(x["check"] == "five_hash" or "hash" in x["check"] for x in row["check"]["failing"]))
        self.assertIn("NOT CHECKED: the KV row has no ready_hash", json.dumps(row))
        self.assertNotIn("branch", row)

    def test_ready_hash_override_file_is_the_inputs_not_the_kv(self):
        kvl = make_kvl({"1": 1})
        out = go(kvl, ["1"], ready_hash={"1": "h"})
        self.assertEqual(out["rows"][0]["facts"]["five_hash"]["ready"], "h")

    def test_kv7_reads_as_engine_5_not_1(self):
        out = go(make_kvl({"1": 7, "2": 8}), ["1", "2"])
        self.assertEqual(out["rows"][0]["stage"], 5)
        self.assertEqual(out["rows"][1]["stage"], 6)
        self.assertIn("not 1", out["rows"][0]["skipped"])

    def test_provisional_stage_is_named(self):
        out = go(make_kvl({"1": 3, "2": 6}), ["1", "2"])
        self.assertIn("provisional", out["rows"][0]["skipped"])
        self.assertIn("provisional", out["rows"][1]["skipped"])
        self.assertEqual((out["rows"][0]["stage"], out["rows"][1]["stage"]), (3, 4))

    def test_missing_row_is_not_checked(self):
        out = go(make_kvl({"1": 1}), ["99"])
        self.assertIn("no row in the KV", out["rows"][0]["skipped"])

    def test_stage_two_cannot_resume_the_head_is_not_checked(self):
        out = go(make_kvl({"1": 2}), ["1"])
        self.assertIn("NOT CHECKED: the KV row has no entry_head", out["rows"][0]["skipped"])

    def test_busy_tickets_are_the_engine_stage_2_to_4_rows_of_the_kv(self):
        kvl = make_kvl({"1": 1, "2": 2, "3": 5, "4": 7})      # KV 5 -> engine 3 (provisional), KV 7 -> engine 5
        out = go(kvl, ["1"], queue=["1"], files={"1": ["a"], "2": ["a"], "3": ["b"], "4": ["a"]})
        busy = out["rows"][0]["facts"]["busy"]
        self.assertEqual(sorted((b["ticket"], b["stage"]) for b in busy), [("2", 2), ("3", 3)])
        self.assertTrue(any("clash" in x["check"] or x["check"] == "file_clash" for x in out["rows"][0]["check"]["failing"]))

    def test_it_never_writes_the_kv(self):
        kvl = make_kvl({"1": 1, "2": 7})
        before = snapshot(kvl)
        go(kvl, ["1", "2"], queue=["1"])
        self.assertEqual(snapshot(kvl), before)

    def test_exit_code_is_2_when_anything_is_not_checked(self):
        out = go(make_kvl({"1": 1}), ["1"])
        self.assertEqual(pickup_path.kv_exit(out), 2)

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
