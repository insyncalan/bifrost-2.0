"""Row 2152: back_move.run_kv (--kv, to 1) hardened: odd rows are one NOT CHECKED line (the next ticket still runs), a bool or float stage is never a duplicate, the CLI carries a per-stop --event-id, a raised write says NOT CHECKED, a bad revision is REFUSED. Fake bucket under the real KVLedger and guard.write; nothing real is opened."""
import contextlib
import io
import json
import unittest
from unittest import mock

from bifrost import back_move as bm
from bifrost import kv_ledger
from tests import kvfake_merge as fk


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
                with mock.patch.object(kv_ledger, "cli_open", lambda by: k), contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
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
            with mock.patch.object(kv_ledger, "cli_open", lambda by: k), contextlib.redirect_stdout(out):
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


if __name__ == "__main__":
    unittest.main()
