"""Row 2061 (G11): reentry_tick --apply writes each entering re-entry ticket through KVLedger.move (one compare-and-set write), dry by default.
Fakes only: the in-memory KV of kvfake_merge under the real KVLedger and ledger_guard; the entry check is patched to pass; nothing real is opened."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import kvfake_merge  # noqa: E402
import reentry_tick  # noqa: E402

STOP = {"at": 1000, "reason": "waiting on a ruling", "by": "Jarvis"}
PASS = {"result": "pass", "failing": []}
F = {"claim": {"owners": ["L1"]}}          # a stopped ticket enters for its claim lead


def row(stage=1, stopped=None):
    r = {"row": 1, "stage": stage, "stage_numbering": 2}
    if stopped:
        r["stopped"] = dict(STOP)
    return r


def kv(rows):
    return kvfake_merge.kvl(rows)


def run(k, queue, apply, facts=None, **kw):
    facts = {t: F for t in queue} if facts is None else facts
    with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value=PASS):
        return reentry_tick.run_kv(k, queue, facts, "L1", 0, 10, apply=apply, **kw)


class Apply(unittest.TestCase):
    def test_dry_run_makes_0_writes(self):
        k = kv({"7": row(1, True), "8": row(1)})
        code, out = run(k, ["8"], apply=False, facts={"7": F, "8": F})
        self.assertEqual((code, k.bucket.updates), (0, []))
        self.assertTrue(out["dry"])
        self.assertEqual([e["ticket"] for e in out["enter"]], ["7", "8"])

    def test_apply_writes_one_cas_move_per_entering_stopped_ticket(self):
        k = kv({"7": row(1, True), "8": row(1), "9": row(1, True), "5": row(2, True)})
        code, out = run(k, ["8"], apply=True, facts={"7": F, "8": F})      # 9 has no facts: skipped; 5 is not at stage 1: skipped
        self.assertEqual(code, 0)
        self.assertEqual(k.bucket.updates, ["7"])          # 1 write: the entering stopped ticket only
        self.assertEqual(k.bucket.row("7")["stage"], 2)
        self.assertIsNone(k.bucket.row("7").get("stopped"))
        self.assertEqual(k.bucket.row("8")["stage"], 1)    # entering but not stopped: not written here
        self.assertEqual(k.bucket.row("9")["stage"], 1)
        self.assertEqual(k.bucket.row("5")["stage"], 2)

    def test_a_stale_row_is_refused_and_not_written(self):
        k = kv({"7": row(1, True)})
        real_rows = k.rows

        def rows_then_change():
            got = real_rows()
            r = k.bucket.row("7")
            r["reason_note"] = "changed"
            k.bucket.rev += 1
            k.bucket.d["7"] = (__import__("json").dumps(r).encode(), k.bucket.rev)
            return got
        k.rows = rows_then_change
        code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual((code, k.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED: ticket 7 changed since the read (revision), nothing written", out["not_checked"])
        self.assertEqual(k.bucket.row("7")["stage"], 1)

    def test_apply_with_not_checked_lines_writes_nothing(self):
        bad = row(1, True)
        bad["stopped"] = {"at": "x"}                          # malformed stop: NOT CHECKED
        k = kv({"7": row(1, True), "6": bad})
        code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual((code, k.bucket.updates), (2, []))
        self.assertTrue(out["not_checked"])

    def test_the_cli_has_an_apply_flag_and_dry_is_the_default(self):
        k = kv({"7": row(1, True)})
        seen = []
        with mock.patch.object(reentry_tick.kv_ledger, "open_live", return_value=k), \
                mock.patch.object(reentry_tick, "run_kv", side_effect=lambda *a, **kw: seen.append(kw.get("apply")) or (0, {})), \
                contextlib.redirect_stdout(io.StringIO()):
            reentry_tick.main(["--kv"])
            reentry_tick.main(["--kv", "--apply"])
        self.assertEqual(seen, [False, True])


if __name__ == "__main__":
    unittest.main()
