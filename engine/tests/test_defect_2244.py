"""Row 2244 (Bifrost 2.0 defect): nothing wrote p and rank on the KV row from the board Priority. tools/board_priority_sync.py does, through KVLedger.set_p_rank (the guard), dry by default.
Reproduced on main 066ac9cb: tools/board_priority_sync.py does not exist, so every test below fails there (ModuleNotFoundError).
Stubs and temp folders only: an in-memory KV (kvfake_merge) under the tower-ref guard, a stub store reader, a fake clock. No real KV, no gh, no Dum-E, no subprocess."""
import importlib
import json
import os
import socket
import subprocess
import sys
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
import kvfake_merge  # noqa: E402

NOW = 1_800_000_000
REPO = "insyncalan/clark-plan"


def tool():
    return importlib.import_module("board_priority_sync")


def row(**kw):
    return dict({"stage": 1, "stage_numbering": 2, "title": "t"}, **kw)


def item(n, prio="MISSING", rank="MISSING"):
    it = {"id": "PVTI_%s" % n, "type": "Issue", "status": "1 Ready for Build", "content": {"repository": REPO, "number": n}}
    if prio != "MISSING":
        it["priority"] = prio
    if rank != "MISSING":
        it["rank"] = rank
    return it


def store(items, fetched_at=NOW - 10):
    doc = {"body": json.dumps(items)}
    if fetched_at != "MISSING":
        doc["fetched_at"] = fetched_at
    return json.dumps(doc).encode()


def run(items_or_bytes, rows, args=(), fetched_at=NOW - 10, kv=None):
    """-> (exit code, lines, kv, kvl). A tool that hangs fails the test (bounded in a thread)."""
    kvl = kv or kvfake_merge.kvl(rows)
    if kvl.loop.is_closed():      # the tool closes the ledger it opened: a second run opens a new one over the same bucket
        new = kvfake_merge.kvl({})
        new.b = new.bucket = kvl.bucket
        new.guard = kvl.guard
        kvl = new
    data = items_or_bytes if isinstance(items_or_bytes, bytes) else store(items_or_bytes, fetched_at)
    lines, res = [], []

    def go():
        res.append(tool().main(list(args), out=lines.append, store_read=lambda: data, opener=lambda by: kvl, clock=lambda: NOW))
    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(30)
    if t.is_alive():
        raise AssertionError("the tool hangs")
    return res[0], lines, kvl, kvl.bucket


def nc(lines):
    return [x for x in lines if x.startswith("NOT CHECKED")]


class Defect2244(unittest.TestCase):
    def test_dry_by_default_then_apply_sets_p_through_the_guard(self):
        rows = {str(n): row() for n in (1, 2, 3, 4)}
        items = [item(1, "P0", 5), item(2, "P1"), item(3, "P2"), item(4, "P3")]
        code, lines, kvl, b = run(items, rows)
        self.assertEqual(code, 0, lines)
        self.assertEqual(len([x for x in lines if x.startswith("plan ")]), 4, lines)
        self.assertEqual(b.updates, [])
        self.assertTrue(all("p" not in b.row(n) for n in rows))
        code, lines, kvl, b = run(items, rows, ["--apply"])
        self.assertEqual(code, 0, lines)
        self.assertEqual(len(b.updates), 4)
        self.assertEqual([b.row(n)["p"] for n in "1234"], ["P0", "P1", "P2", "P3"])
        self.assertEqual(b.row("1")["rank"], 5)
        self.assertTrue(all("rank" not in b.row(n) for n in "234"))
        self.assertEqual(b.row("1")["title"], "t")

    def test_a_hostile_priority_is_not_checked_and_nothing_is_written(self):
        bad = ["P9", "p0", ["P0"], "P" * 10000, None, 1, True, ""]
        rows = {str(i): row() for i in range(1, 9)}
        items = [item(i + 1, v) for i, v in enumerate(bad)]
        code, lines, kvl, b = run(items, rows, ["--apply"])
        self.assertEqual(code, 2)
        self.assertEqual(len(nc(lines)), 8, lines)
        self.assertEqual(b.updates, [])
        self.assertTrue(all(len(x) < 400 for x in lines))
        # a missing Priority key and a hostile rank are NOT CHECKED too
        code, lines, kvl, b = run([item(1), item(2, "P0", -1), item(3, "P0", True), item(4, "P0", "3")], {str(i): row() for i in range(1, 5)}, ["--apply"])
        self.assertEqual((code, len(nc(lines)), b.updates), (2, 4, []), lines)

    def test_two_items_for_one_row_and_a_row_not_in_kv_write_nothing(self):
        rows = {"1": row(), "2": row()}
        items = [item(1, "P0"), item(1, "P2"), item(2, "P1"), item(9, "P0")]
        code, lines, kvl, b = run(items, rows, ["--apply"])
        self.assertEqual(b.updates, ["2"])
        self.assertEqual(len(nc(lines)), 2, lines)      # the two-card ticket and the missing row, both NOT CHECKED (Jarvis 09:17)
        self.assertIn("ticket 1", nc(lines)[0])
        self.assertTrue(any(x.startswith("NOT CHECKED: missing ticket 9") for x in lines), lines)
        self.assertNotIn("9", b.d)
        self.assertNotIn("p", b.row("1"))

    def test_a_second_run_makes_zero_writes(self):
        rows = {"1": row(), "2": row()}
        items = [item(1, "P0", 2), item(2, "P1")]
        code, lines, kvl, b = run(items, rows, ["--apply"])
        self.assertEqual(len(b.updates), 2)
        code, lines, kvl, b = run(items, rows, ["--apply"], kv=kvl)
        self.assertEqual((code, len(b.updates)), (0, 2), lines)
        code, lines, kvl, b = run([item(1, "P0", 2), item(2, "P3")], rows, ["--apply"], kv=kvl)
        self.assertEqual(len(b.updates), 3)
        self.assertEqual(b.row("2")["p"], "P3")

    def test_a_failed_write_keeps_the_old_state(self):
        rows = {str(n): row() for n in (1, 2, 3)}
        kvl = kvfake_merge.kvl(rows)

        def boom(k):
            if k == "2":
                raise RuntimeError("bucket down")
        kvl.bucket.before_update = boom
        items = [item(1, "P0"), item(2, "P1"), item(3, "P2")]
        code, lines, kvl, b = run(items, rows, ["--apply"], kv=kvl)
        self.assertEqual(code, 2)
        self.assertEqual(b.updates, ["1", "3"])
        self.assertNotIn("p", b.row("2"))
        self.assertTrue(any("ticket 2" in x and "bucket down" in x for x in lines), lines)
        b.before_update = None
        code, lines, kvl, b = run(items, rows, ["--apply"], kv=kvl)
        self.assertEqual((code, b.updates), (0, ["1", "3", "2"]), lines)
        self.assertEqual(b.row("2")["p"], "P1")

    def test_a_stale_items_file_is_not_checked(self):
        rows = {"1": row()}
        for bad in (NOW - 100000, "MISSING", True, NOW + 100000, "123", None, float("nan")):
            data = store([item(1, "P0")], bad) if bad == bad else json.dumps({"body": "[]", "fetched_at": float("nan")}).encode()
            code, lines, kvl, b = run(data, rows, ["--apply"])
            self.assertEqual((code, b.updates), (2, []), (bad, lines))
            self.assertEqual(len(nc(lines)), 1, (bad, lines))
        code, lines, kvl, b = run([item(1, "P0")], rows, ["--apply"], fetched_at=NOW - 10)      # fresh: written
        self.assertEqual(b.updates, ["1"])
        # not a file, not json, body not text
        for data in (b"", b"[1]", b"{", json.dumps({"fetched_at": NOW, "body": 5}).encode(), json.dumps({"fetched_at": NOW, "body": "{"}).encode(), json.dumps({"fetched_at": NOW, "body": "{}"}).encode()):
            code, lines, kvl, b = run(data, {"1": row()}, ["--apply"])
            self.assertEqual((code, b.updates, len(nc(lines))), (2, [], 1), (data, lines))

    def test_a_guard_refusal_is_reported_and_not_retried(self):
        rows = {"1": row()}
        calls = []

        def refuse(self, ticket, **kw):
            calls.append(ticket)
            raise kv_ledger.Refused("REFUSED: guard says no for the test")
        with mock.patch.object(kv_ledger.KVLedger, "set_p_rank", refuse):
            code, lines, kvl, b = run([item(1, "P0")], rows, ["--apply"])
        self.assertEqual(calls, ["1"])
        self.assertEqual(code, 2)
        self.assertEqual(len([x for x in lines if "guard says no for the test" in x]), 1, lines)
        # the guard itself rejects the write: one call, one report
        kvl = kvfake_merge.kvl(rows)
        n = []

        class G:
            async def write(self, *a, **k):
                n.append(1)
                raise ValueError("guard: write refused for the test")
        kvl.guard = G()
        code, lines, kvl, b = run([item(1, "P0")], rows, ["--apply"], kv=kvl)
        self.assertEqual((code, len(n)), (2, 1))
        self.assertEqual(len([x for x in lines if "write refused for the test" in x]), 1, lines)

    def test_the_writer_reads_the_stored_items_only(self):
        rows = {"1": row()}
        kv0 = kvfake_merge.kvl(rows)      # its event loop opens a socketpair: made before the patches
        tool()

        def no(*a, **k):
            raise AssertionError("network or subprocess call")
        with mock.patch.object(subprocess, "run", no), mock.patch.object(subprocess, "Popen", no), mock.patch.object(socket, "socket", no), mock.patch.object(socket, "create_connection", no):
            code, lines, kvl, b = run([item(1, "P0")], rows, ["--apply"], kv=kv0)
        self.assertEqual((code, b.updates), (0, ["1"]), lines)
        with open(os.path.join(ROOT, "tools", "board_priority_sync.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("dume_client", src)


if __name__ == "__main__":
    unittest.main()
