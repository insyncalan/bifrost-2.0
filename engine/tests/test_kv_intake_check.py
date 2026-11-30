"""intake_check --kv: the stage comes from the KV by name, the event facts are NOT CHECKED."""
import asyncio
import io
import json
import os
import sys
import unittest
from unittest import mock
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


from bifrost import intake_check  # noqa: E402


def board(**kw):
    return {"tickets": {t: {"project_fields": {"Status": {"raw": raw}}, "issue_state": "open"} for t, raw in kw.items()}}


class KvIntake(unittest.TestCase):
    def setUp(self):
        self.kvl = make_kvl({"1": 7, "2": 8, "3": 3, "4": 6, "5": 2})

    def test_kv7_reads_as_engine_5_and_kv8_as_engine_6(self):
        flags, nc, st = intake_check.run_kv(self.kvl, board=board(**{"1": "5 Merged", "2": "6 Released"}))
        self.assertEqual(flags, [])
        self.assertEqual(st["1"], (5, False))
        self.assertEqual(st["2"], (6, False))

    def test_a_board_mismatch_uses_the_engine_stage(self):
        flags, _nc, _st = intake_check.run_kv(self.kvl, board=board(**{"1": "6 Released"}))
        f = [x for x in flags if x["ticket"] == "1"]
        self.assertEqual((len(f), f[0]["flag"], f[0]["ledger_stage"], f[0]["board_stage"]), (1, "c", 5, 6))

    def test_provisional_stage_is_flagged_in_words(self):
        _f, nc, st = intake_check.run_kv(self.kvl)
        self.assertEqual((st["3"], st["4"], st["5"]), ((3, True), (4, True), (2, False)))
        self.assertTrue(any("provisional" in x and x.startswith("not checked: 3 ") for x in nc))

    def test_provisional_board_mismatch_is_not_a_flag(self):
        flags, nc, _st = intake_check.run_kv(self.kvl, board=board(**{"4": "3 QA"}))
        self.assertEqual([f for f in flags if f["ticket"] == "4"], [])
        self.assertTrue(any("provisional" in x and "4" in x and "board" in x for x in nc))

    def test_missing_row_is_not_checked(self):
        flags, nc, st = intake_check.run_kv(self.kvl, tickets=["99"])
        self.assertEqual((flags, st), ([], {}))
        self.assertTrue(any("99" in x and "no row in the KV" in x for x in nc))

    def test_event_data_is_not_checked_for_every_ticket(self):
        flags, nc, _st = intake_check.run_kv(self.kvl, bodies={"1": "x"})
        self.assertEqual(flags, [])
        for t in "12345":
            self.assertTrue(any(x.startswith("not checked: %s " % t) and "NOT CHECKED: the KV holds no event bodies" in x for x in nc), t)
        self.assertEqual(intake_check.kv_clean(flags, nc), None)

    def test_it_never_writes_the_kv(self):
        before = snapshot(self.kvl)
        intake_check.run_kv(self.kvl, board=board(**{"1": "6 Released"}))
        self.assertEqual(snapshot(self.kvl), before)

    def test_cli_kv_says_live_kv_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), redirect_stdout(out), redirect_stderr(err):
            rc = intake_check.main(["--kv"])
        self.assertEqual(rc, 2)
        self.assertEqual(err.getvalue().strip(), "NOT CHECKED: live KV not reachable: x")
        self.assertEqual(out.getvalue(), "")

    def test_sqlite_mode_still_needs_db(self):
        self.assertEqual(intake_check.main([]), 2)


if __name__ == "__main__":
    unittest.main()
