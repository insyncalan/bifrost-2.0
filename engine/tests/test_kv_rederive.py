"""rederive --kv: the KV row has no event log, so there is nothing to re-derive: NOT CHECKED, exit 2, the KV untouched."""
import asyncio
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tower-ref"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import fake_kv  # noqa: E402
import ledger_guard  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from bifrost import rederive as MOD  # noqa: E402

WANT = "NOT CHECKED: the KV ledger holds no events (no READY_CHECK_PASSED body / QA_CHECK_RESULT per head): nothing to re-derive"


def make():
    b = fake_kv.FakeKV()
    loop = asyncio.new_event_loop()
    for k, v in {"1233": {"row": 1233, "stage": 1}, "1234": {"row": 1234, "stage": 4}}.items():
        loop.run_until_complete(b.put(k, json.dumps(v).encode()))
    loop.close()
    return b


class Kv(unittest.TestCase):
    def setUp(self):
        self.b = make()
        self.kvl = kv_ledger.KVLedger(self.b, ledger_guard, by="t")

    def tearDown(self):
        self.kvl.close()

    def test_one_line_per_ticket_and_exit_2(self):
        code, lines = MOD.run_kv(self.kvl, ["1233", "1234"], apply=False)
        self.assertEqual(code, 2)
        self.assertEqual(lines, ["1233: " + WANT, "1234: " + WANT])

    def test_apply_writes_nothing(self):
        before = (self.b._rev, {k: [e.revision for e in v] for k, v in self.b._h.items()})
        code, _ = MOD.run_kv(self.kvl, ["1233", "1234"], apply=True)
        self.assertEqual(code, 2)
        self.assertEqual((self.b._rev, {k: [e.revision for e in v] for k, v in self.b._h.items()}), before)

    def test_main_kv_flag(self):
        err = io.StringIO()
        opened = []

        class Handle:      # not a store: run_kv of this tool reads nothing from it, the CLI only has to open and close it
            def close(self):
                opened.append("closed")
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: Handle()), contextlib.redirect_stderr(err):
            code = MOD.main(["--kv", "--ticket", "1233", "--apply"])
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue().splitlines(), ["1233: " + WANT])

    def test_main_kv_flag_not_reachable_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
            code = MOD.main(["--kv", "--ticket", "1233"])
        self.assertEqual((code, err.getvalue().strip()), (2, "NOT CHECKED: live KV not reachable: x"))

    def test_main_without_kv_still_needs_its_arguments(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            MOD.main(["--ticket", "1233"])


if __name__ == "__main__":
    unittest.main()
