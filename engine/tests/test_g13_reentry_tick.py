"""G13 (plan C12): tools/reentry_tick.py is the dry caller for reentry_queue + pickup_plan over the live KV. It writes nothing and keeps no second ledger copy."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from tests import kvfix

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reentry_tick  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

HEAD = "a" * 40


class CountingKV:
    """Wraps a bucket: counts every write call (put, create, update, delete, purge)."""
    def __init__(self, b):
        self.b, self.writes = b, 0

    def __getattr__(self, n):
        v = getattr(self.b, n)
        if n in ("put", "create", "update", "delete", "purge"):
            def w(*a, **k):
                self.writes += 1
                return v(*a, **k)
            return w
        return v


def kvl(stages):
    k, _ = kvfix.make({t: {"row": int(t), "stage": s} for t, s in stages.items()})
    k.b = CountingKV(k.b)
    return k


class Tick(unittest.TestCase):
    def test_a_stopped_ticket_comes_first(self):
        k = kvl({"7": 1, "3": 1})
        code, got = reentry_tick.run_kv(k, ["3", "7"], stopped=[("7", 2000)])
        self.assertEqual(code, 0)
        self.assertEqual(got["queue"], ["7", "3"])
        self.assertEqual(got["stopped"], ["7"])

    def test_a_skipped_ticket_is_listed_with_its_reason(self):
        k = kvl({"7": 1, "3": 1})
        bad = {"ticket": "7", "head": HEAD, "stamp": "stale"}
        code, got = reentry_tick.run_kv(k, ["3"], facts={"7": bad}, stopped=[("7", 2000)])
        self.assertEqual(got["enter"], [])
        skipped = {s["ticket"]: s["why"] for s in got["skipped"]}
        self.assertEqual(sorted(skipped), ["3", "7"])
        self.assertTrue(skipped["7"])
        self.assertTrue(skipped["3"][0].startswith("not checked"))

    def test_a_ticket_not_in_ready_in_the_kv_is_skipped(self):
        k = kvl({"7": 2, "8": 1})
        _, got = reentry_tick.run_kv(k, ["8", "9"], stopped=[("7", 1)])
        why = {s["ticket"]: s["why"][0] for s in got["skipped"]}
        self.assertIn("not in Ready for Build", why["7"])
        self.assertIn("not in Ready for Build", why["9"])

    def test_no_stopped_input_is_not_checked_exit_2(self):
        k = kvl({"3": 1})
        code, got = reentry_tick.run_kv(k, ["3"])
        self.assertEqual(code, 2)
        self.assertEqual(got["not_checked"], [reentry_tick.STOPPED_NC])
        self.assertEqual(reentry_tick.run_kv(k, [], stopped=[])[0], 0)

    def test_it_reads_the_kv_and_puts_nothing(self):
        k = kvl({"7": 1, "8": 1})
        before = k.rows()
        reentry_tick.run_kv(k, ["3"], stopped=[("7", 1), ("8", 2)])
        self.assertEqual(k.b.writes, 0)
        self.assertEqual(k.rows(), before)

    def test_no_second_copy_and_no_writer_in_the_source(self):
        src = Path(reentry_tick.__file__).read_text()
        for bad in ("sqlite3", ":memory:", "--apply", ".backup(", "guard.write", ".move("):
            self.assertNotIn(bad, src.split('"""', 2)[2] if bad != "--apply" else src.split("\n", 12)[-1])

    def test_unreadable_live_kv_exits_2_and_unreadable_input_too(self):
        d = tempfile.mkdtemp()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()) as out:
            code = reentry_tick.main(["--kv", "--queue", os.path.join(d, "missing.json")])
            bad = os.path.join(d, "s.json")
            Path(bad).write_text(json.dumps("x"))
            code2 = reentry_tick.main(["--kv", "--stopped", bad])
        self.assertEqual((code, code2), (2, 2))
        self.assertEqual(out.getvalue(), "")
        self.assertIn("not checked", err.getvalue())


if __name__ == "__main__":
    unittest.main()
