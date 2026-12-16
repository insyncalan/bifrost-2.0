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
import ready_fix_tick  # noqa: E402  # row 2361: --apply now loads the tower Dum-E client
import reentry_tick  # noqa: E402

STOP = {"at": 1000, "reason": "waiting on a ruling", "by": "builder-x"}
PASS = {"result": "pass", "failing": []}
F = {"claim": {"owners": ["cap"]}}          # a stopped ticket enters for its claim lead


def row(stage=1, stopped=None):
    r = {"row": 1, "stage": stage, "stage_numbering": 2, "owner": "cap"}
    if stopped:
        r["stopped"] = dict(STOP)
    return r


def kv(rows):
    return kvfake_merge.kvl(rows)


def run(k, queue, apply, facts=None, **kw):
    facts = {t: F for t in queue} if facts is None else facts
    with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value=PASS):
        return reentry_tick.run_kv(k, queue, facts, "cap", 0, 10, apply=apply, **kw)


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
        with mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **kw: (lambda *x, **y: {"status": "done"})), \
                mock.patch.object(reentry_tick.kv_ledger, "open_live", return_value=k), \
                mock.patch.object(reentry_tick, "run_kv", side_effect=lambda *a, **kw: seen.append(kw.get("apply")) or (0, {})), \
                contextlib.redirect_stdout(io.StringIO()):
            reentry_tick.main(["--kv"])
            reentry_tick.main(["--kv", "--apply"])
        self.assertEqual(seen, [False, True])


def stopped_pair():
    return kv({"7": row(1, True), "9": row(1, True)})


def bump_before_update(k, key):
    """Hook: just before the update of `key` another writer changes the row (new revision), so the real compare-and-set is lost."""
    def hook(t):
        if t == key:
            r = k.bucket.row(t)
            k.bucket.rev += 1
            k.bucket.d[t] = (__import__("json").dumps(r).encode(), k.bucket.rev)
    k.bucket.before_update = hook


class ApplyResult(unittest.TestCase):
    def test_apply_result_is_not_dry_and_lists_exactly_what_was_written(self):
        k = kv({"7": row(1, True)})
        code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual(code, 0)
        self.assertIs(out["dry"], False)
        self.assertEqual(out["applied"], [{"ticket": "7", "frm": 1, "to": 2, "applied": True}])

    def test_second_apply_is_a_no_op(self):
        k = kv({"7": row(1, True)})
        run(k, [], apply=True, facts={"7": F})
        self.assertEqual(k.bucket.updates, ["7"])
        code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual((code, k.bucket.updates, out["applied"]), (0, ["7"], []))

    def test_a_ticket_whose_get_returns_none_is_not_checked_not_a_traceback(self):
        k = kv({"7": row(1, True)})
        k.get = lambda t: None
        code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual((code, k.bucket.updates, out["applied"]), (2, [], []))
        self.assertEqual(out["not_checked"], ["NOT CHECKED: ticket 7 changed since the read (revision), nothing written"])

    def test_if_rev_is_the_revision_of_the_get_a_same_content_rewrite_is_refused(self):
        k = kv({"7": row(1, True)})
        real_get, calls = k.get, []

        def get_then_rewrite(t):
            got = real_get(t)       # the revision this tool read ...
            if not calls:           # ... then (first get only) another writer saves the identical content again: new revision
                r = k.bucket.row(t)
                k.bucket.rev += 1
                k.bucket.d[t] = (__import__("json").dumps(r).encode(), k.bucket.rev)
            calls.append(t)
            return got
        k.get = get_then_rewrite
        code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual((code, k.bucket.updates, out["applied"]), (2, [], []))
        self.assertEqual(k.bucket.row("7")["stage"], 1)
        self.assertEqual(out["not_checked"], ["NOT CHECKED: ticket 7 changed since the read (revision), nothing written"])

    def test_the_guard_gets_cmd_reentry_tick(self):
        k = kv({"7": row(1, True)})
        seen = []
        real = k.guard.write

        async def spy(*a, **kw):
            seen.append(kw.get("cmd"))
            return await real(*a, **kw)
        with mock.patch.object(k.guard, "write", spy):
            code, out = run(k, [], apply=True, facts={"7": F})
        self.assertEqual((code, seen), (0, ["reentry_tick"]))


class LostWrite(unittest.TestCase):
    def test_first_write_ok_second_lost_compare_and_set_lists_the_first_and_exits_2(self):
        k = stopped_pair()
        bump_before_update(k, "9")
        code, out = run(k, [], apply=True, facts={"7": F, "9": F})
        self.assertEqual(code, 2)
        self.assertEqual(out["applied"], [{"ticket": "7", "frm": 1, "to": 2, "applied": True}])
        self.assertEqual(out["not_checked"], ["NOT CHECKED: ticket 9 not written (WrongLast)"])
        self.assertEqual((k.bucket.row("7")["stage"], k.bucket.row("9")["stage"]), (2, 1))

    def test_a_guard_refusal_on_one_ticket_is_the_same_line_with_its_type(self):
        k = stopped_pair()
        real = k.guard.write

        async def refuse_9(b, key, *a, **kw):
            if key == "9":
                raise k.guard.StageGateRefused("row 9 stays")
            return await real(b, key, *a, **kw)
        with mock.patch.object(k.guard, "write", refuse_9):
            code, out = run(k, [], apply=True, facts={"7": F, "9": F})
        self.assertEqual((code, [a["ticket"] for a in out["applied"]]), (2, ["7"]))
        self.assertEqual(out["not_checked"], ["NOT CHECKED: ticket 9 not written (StageGateRefused)"])

    def test_the_cli_prints_the_applied_list_after_a_first_write_and_exits_2_without_a_traceback(self):
        k = stopped_pair()
        bump_before_update(k, "9")
        import json
        import tempfile
        d = tempfile.mkdtemp()
        fp = os.path.join(d, "f.json")
        with open(fp, "w", encoding="utf-8") as fh:
            json.dump({"7": F, "9": F}, fh)
        buf, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **kw: (lambda *x, **y: {"status": "done"})), \
                mock.patch.object(reentry_tick.kv_ledger, "open_live", return_value=k), \
                mock.patch.object(reentry_tick.entry_check, "entry_check", return_value=PASS), \
                contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = reentry_tick.main(["--kv", "--apply", "--facts", fp, "--lead", "cap"])
        got = json.loads(buf.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual([a["ticket"] for a in got["applied"]], ["7"])
        self.assertEqual(got["not_checked"], ["NOT CHECKED: ticket 9 not written (WrongLast)"])
        self.assertNotIn("Traceback", err.getvalue() + buf.getvalue())


if __name__ == "__main__":
    unittest.main()
