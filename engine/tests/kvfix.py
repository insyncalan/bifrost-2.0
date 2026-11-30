"""Shared fixture of the three test_kv_* files: a KVLedger over tower-ref FakeKV, the tower guard, a log in a tmp dir."""
import asyncio
import json
import os
import sys
import tempfile

REF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tower-ref")
sys.path.insert(0, REF)
import fake_kv  # noqa: E402
import ledger_guard  # noqa: E402
from bifrost import kv_ledger  # noqa: E402


def make(rows, by="tool"):
    b = fake_kv.FakeKV()
    loop = asyncio.new_event_loop()
    for k, v in rows.items():
        loop.run_until_complete(b.put(k, json.dumps(v).encode()))
    loop.close()
    log = os.path.join(tempfile.mkdtemp(), "fixes.log")
    return kv_ledger.KVLedger(b, ledger_guard, by=by, log_path=log), log


def log_lines(log):
    if not os.path.exists(log):
        return []
    with open(log) as f:
        return f.read().strip().splitlines()
