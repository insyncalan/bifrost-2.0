"""Row 2152: back_move.run_kv (--kv, to 1) hardened: odd rows are one NOT CHECKED line (the next ticket still runs), a bool or float stage is never a duplicate, the CLI carries a per-stop --event-id, a raised write says NOT CHECKED, a bad revision is REFUSED. Fake bucket under the real KVLedger and guard.write; nothing real is opened."""
import contextlib
import io
import json
import unittest
from unittest import mock

from bifrost import back_move as bm
from bifrost import kv_ledger
from tests import kvfake_merge as fk

import os  # row 2361
import sys  # row 2361
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))  # row 2361: ready_fix_tick.load_dume is faked under --apply
import ready_fix_tick  # noqa: E402  row 2361


def krow(stage, **k):
    return dict(dict(row=1, stage=stage, pr=7, title="t", owner="o", stage_numbering=2), **k)


class Odd(unittest.TestCase):
    def test_odd_rows_are_one_not_checked_line_and_the_next_ticket_runs(self):
        k = fk.kvl({"2": krow(2, row=2)})
        shapes = {
            "notchecked": lambda t: (_ for _ in ()).throw(kv_ledger.NotChecked("NOT CHECKED: read of ticket x failed: Boom")),
            "list": lambda t: ([1, 2], 3),
            "int": lambda t: (5, 3),
            "nonjson": lambda t: (_ for _ in ()).throw(ValueError("Expecting value")),
        }
        real = k.get
        k.close = lambda: None      # main closes the store; the fake is reused across shapes
        for name, fn in shapes.items():
            with self.subTest(shape=name):
                k.get = lambda t, fn=fn, real=real: fn(t) if t == "bad" else real(t)
                err, out = io.StringIO(), io.StringIO()
                with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: k), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k2: (lambda *x, **y: {"status": "done"})), contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                    code = bm.main(["--kv", "--ticket", "bad,2", "--to", "1", "--apply"])
                self.assertEqual(code, 2)
                bad = [ln for ln in err.getvalue().splitlines() if ln.strip()]
                self.assertEqual(len(bad), 1, err.getvalue())
                self.assertIn("NOT CHECKED", bad[0])
                self.assertIn("applied 2: KV stage 2 -> 1", out.getvalue())
                k.bucket.d["2"] = (json.dumps(krow(2, row=2)).encode(), k.bucket.rev)      # reset for the next shape


class StageType(unittest.TestCase):
    def test_a_bool_or_float_stage_is_not_a_duplicate(self):
        for bad in (True, 1.0):
            with self.subTest(stage=bad):
                k = fk.kvl({"12": krow(bad, row=12, back_move_key="12:2>1:")})
                code, lines = bm.run_kv(k, "12", "1", apply=True)
                self.assertEqual(code, 2)
                self.assertIn("NOT CHECKED", lines[0])
                self.assertNotIn("duplicate", " ".join(lines))
                self.assertEqual(k.bucket.updates, [])


class Stops(unittest.TestCase):
    def test_a_second_stop_is_not_a_duplicate(self):
        k = fk.kvl({"1": krow(2)})
        k.close = lambda: None
        for ev in ("1:BUILD_STOPPED:10", "1:BUILD_STOPPED:20"):
            out = io.StringIO()
            with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: k), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k2: (lambda *x, **y: {"status": "done"})), contextlib.redirect_stdout(out):
                code = bm.main(["--kv", "--ticket", "1", "--to", "1", "--apply", "--event-id", ev])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("applied 1", out.getvalue())
            self.assertNotIn("duplicate", out.getvalue())
            self.assertEqual(k.bucket.row("1")["back_move_key"], "1:2>1:" + ev)
            k.bucket.d["1"] = (json.dumps(dict(k.bucket.row("1"), stage=2)).encode(), k.bucket.rev + 1)      # the row builds again
            k.bucket.rev += 1
        self.assertEqual(len(k.bucket.updates), 2)


class RaisedWrite(unittest.TestCase):
    def test_a_raised_write_says_not_checked(self):
        k = fk.kvl({"1": krow(2)})

        def move(*a, **kw):
            raise TimeoutError("after commit")
        k.move = move
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", lines[0])
        self.assertIn("whether", lines[0])
        self.assertNotIn("nothing written", lines[0])


class Rev(unittest.TestCase):
    def test_if_rev_must_be_a_positive_int(self):
        for bad in (None, 0, -1, "1"):
            with self.subTest(rev=bad):
                k = fk.kvl({"1": krow(2)})
                real = k.get
                k.get = lambda t, real=real, bad=bad: (real(t)[0], bad)
                code, lines = bm.run_kv(k, "1", "1", apply=True)
                self.assertEqual(code, 1)
                self.assertIn("REFUSED", lines[0])
                self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 2))


class SecondRead(unittest.TestCase):
    """Row 2152, fixes from the second read (two hostile reads)."""

    def test_without_event_id_a_row_at_1_with_a_stale_key_is_not_a_duplicate(self):      # read 1 finding 1, read 2 finding 3
        k = fk.kvl({"1": krow(1, back_move_key="1:2>1:")})
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 0)
        self.assertNotIn("duplicate", " ".join(lines))
        self.assertIn("nothing to do", lines[0])
        self.assertEqual(k.bucket.updates, [])

    def test_an_empty_or_blank_event_id_is_the_same_as_no_event_id(self):      # read 2 finding 3
        for ev in ("", "  ", None):
            with self.subTest(ev=ev):
                k = fk.kvl({"1": krow(1, back_move_key="1:2>1:")})
                code, lines = bm.run_kv(k, "1", "1", apply=True, event_id=ev)
                self.assertEqual(code, 0)
                self.assertNotIn("duplicate", " ".join(lines))

    def test_real_int_stage_same_key_is_still_duplicate(self):      # read 1 finding 3 (positive control)
        k = fk.kvl({"1": krow(1, back_move_key="1:2>1:e5")})
        code, lines = bm.run_kv(k, "1", "1", apply=True, event_id="e5")
        self.assertEqual(code, 0)
        self.assertIn("duplicate", lines[0])
        self.assertEqual(k.bucket.updates, [])

    def test_dry_run_with_bad_rev_is_refused(self):      # read 1 finding 2
        k = fk.kvl({"1": krow(2)})
        real = k.get
        k.get = lambda t: (real(t)[0], 0)
        code, lines = bm.run_kv(k, "1", "1", apply=False)
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", lines[0])

    def test_forward_move_is_not_refused_by_the_back_move_rev_check(self):      # read 1 finding 2
        k = fk.kvl({"1": krow(1)})
        real = k.get
        k.get = lambda t: (real(t)[0], 0)
        code, lines = bm.run_kv(k, "1", "3", apply=True, done_check="x")
        self.assertNotIn("is not a positive whole number", " ".join(lines))

    def test_revision_true_is_refused(self):      # read 2 finding 5
        k = fk.kvl({"1": krow(2)})
        real = k.get
        k.get = lambda t: (real(t)[0], True)
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", lines[0])
        self.assertEqual(k.bucket.updates, [])

    def test_a_lost_compare_and_set_says_nothing_written(self):      # read 2 finding 1
        k = fk.kvl({"1": krow(2)})
        k.bucket.before_update = lambda key: setattr(k.bucket, "d", dict(k.bucket.d, **{key: (k.bucket.d[key][0], 99)}))
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 2)
        self.assertIn("nothing written", lines[0])
        self.assertNotIn("whether", lines[0])
        self.assertEqual(k.bucket.updates, [])

    def test_a_cancelled_write_is_not_checked_and_the_next_ticket_runs(self):      # read 2 finding 2
        import asyncio
        k = fk.kvl({"1": krow(2), "2": krow(2, row=2)})
        k.close = lambda: None
        real = k.move

        def move(ticket, *a, **kw):
            if ticket == "1":
                raise asyncio.CancelledError()
            return real(ticket, *a, **kw)
        k.move = move
        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: k), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k2: (lambda *x, **y: {"status": "done"})), contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = bm.main(["--kv", "--ticket", "1,2", "--to", "1", "--apply", "--event-id", "e"])
        self.assertEqual(code, 2)
        self.assertIn("whether", err.getvalue())
        self.assertIn("applied 2", out.getvalue())

    def test_second_stop_on_row_already_at_1_is_nothing_to_do_and_key_unchanged(self):      # read 2 finding 4
        k = fk.kvl({"1": krow(1, back_move_key="1:2>1:old")})
        code, lines = bm.run_kv(k, "1", "1", apply=True, event_id="new")
        self.assertEqual(code, 0)
        self.assertIn("nothing to do", lines[0])
        self.assertEqual(k.bucket.row("1")["back_move_key"], "1:2>1:old")
        self.assertEqual(k.bucket.updates, [])

    def test_stored_non_json_bytes_via_real_get_is_one_not_checked_line(self):      # read 1 finding 5
        k = fk.kvl({"1": krow(2)})
        k.bucket.d["1"] = (b"{bad", 1)
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(len(lines), 1)
        self.assertIn("NOT CHECKED", lines[0])

    def test_odd_rows_with_another_target_are_one_not_checked_line(self):      # read 2 finding 5
        for row in ([1, 2], 5, "x"):
            with self.subTest(row=row):
                k = fk.kvl({"1": krow(2)})
                k.get = lambda t, row=row: (row, 3)
                for to in ("0", "2", "3"):
                    code, lines = bm.run_kv(k, "1", to, apply=True)
                    self.assertEqual((code, len(lines)), (2, 1))
                    self.assertIn("NOT CHECKED", lines[0])

    def test_event_ids_with_newline_or_colon_are_written_verbatim_and_compared_exactly(self):      # read 2 finding 5
        for ev in ("a\nb", "x:2>1:"):
            with self.subTest(ev=ev):
                k = fk.kvl({"1": krow(2)})
                self.assertEqual(bm.run_kv(k, "1", "1", apply=True, event_id=ev)[0], 0)
                self.assertEqual(k.bucket.row("1")["back_move_key"], "1:2>1:" + ev)
                self.assertIn("duplicate", bm.run_kv(k, "1", "1", apply=True, event_id=ev)[1][0])
                self.assertNotIn("duplicate", bm.run_kv(k, "1", "1", apply=True, event_id="other")[1][0])


if __name__ == "__main__":
    unittest.main()
