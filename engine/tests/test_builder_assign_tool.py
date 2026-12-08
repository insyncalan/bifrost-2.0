"""Row 1913 (Bifrost G11): tools/builder_assign_tick.py, the thin caller of engine/bifrost/builder_assign.py."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import builder_assign_tick as tool  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

HEAD = "a" * 40


class FakeKV:
    """rows(), get(), failed_lines(), close(); a direct write raises."""
    def __init__(self, r):
        self.r, self.closed = r, False

    def rows(self):
        return self.r

    def get(self, t):
        return (self.r[t], 5) if t in self.r else None

    def failed_lines(self):
        return []

    def close(self):
        self.closed = True


def run(argv, kvl=None, write=None, notify=None, picked=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = tool.main(argv, kvl=kvl, write=write, notify=notify, picked=picked)
    return code, out.getvalue(), err.getvalue()


def bfile(tmp, names=("cap", "banner")):
    p = Path(tmp) / "builders.json"
    p.write_text(json.dumps(list(names)))
    return str(p)


class Cli(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.b = bfile(self.d.name)

    def test_dry_default_and_apply_with_an_injected_writer(self):
        calls = []
        kv = FakeKV({"1901": {"stage": 1, "stage_numbering": 2}})
        code, out, _ = run(["1901", "--builders", self.b], kvl=kv, write=calls.append, notify=lambda i: None, picked=["1901"])
        self.assertEqual((code, calls), (0, []))
        rep = json.loads(out)
        self.assertEqual(len(rep["assigned"]), 1)
        self.assertIs(rep["shadow"], True)
        code, out, _ = run(["1901", "--builders", self.b, "--apply"], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), write=calls.append, notify=lambda i: None, picked=["1901"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["rev"], 5)
        rep = json.loads(out)
        self.assertIs(rep["shadow"], False)
        self.assertEqual(rep["writes"], 1)

    def test_no_kv_with_apply_is_not_checked(self):
        orig = kv_ledger.open_live

        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test")
        kv_ledger.open_live = boom
        try:
            code, out, err = run(["1901", "--builders", self.b, "--apply"], notify=lambda i: None, picked=["1901"])
        finally:
            kv_ledger.open_live = orig
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", out + err)

    def test_apply_without_a_notifier_is_refused(self):
        calls = []
        code, out, _ = run(["1901", "--builders", self.b, "--apply"], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), write=calls.append, picked=["1901"])
        self.assertEqual((code, calls), (2, []))
        self.assertIn("NOT CHECKED", out)

    def test_missing_builder_file_is_exit_2(self):
        code, out, err = run(["1901", "--builders", self.d.name + "/nope.json"], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), picked=["1901"])
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED", out + err)

    def test_not_checked_row_is_exit_2(self):
        code, out, _ = run(["1901", "--builders", self.b], kvl=FakeKV({}), picked=["1901"])
        self.assertEqual(code, 2)


class Limits(unittest.TestCase):
    def test_no_session_start_and_no_stage_move(self):
        from bifrost import builder_assign
        src = Path(builder_assign.__file__).read_text(encoding="utf-8")
        tsrc = Path(tool.__file__).read_text(encoding="utf-8")
        self.assertNotIn("subprocess", src)
        self.assertNotIn("mover", tsrc)
        self.assertNotIn(".move(", tsrc)
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            calls = []
            run(["1901", "--builders", bfile(d), "--apply"], kvl=FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), write=calls.append, notify=lambda i: None, picked=["1901"])
        self.assertEqual(set(calls[0]), {"ticket", "builder", "rev"})


class GuardedWriter(unittest.TestCase):
    """Row 1913 review point (#731): the real `guarded_writer` (compare-and-set on the revision read, refuse when a builder is set, write `builder` only), on the real kv_ledger and
    ledger_guard over the in-memory bucket of tests/kvfake_merge. Nothing real is opened."""
    def test_a_matching_rev_writes_builder_only_a_moved_rev_and_a_set_builder_are_refused(self):
        from tests import kvfake_merge as fk
        row = {"stage": 1, "stage_numbering": 2, "title": "t", "src": "s", "by": "x", "ts": "2026-12-02T00:00:00+00:00"}
        k = fk.kvl({"7": dict(row), "8": dict(row), "9": dict(row, builder="B9")})
        write = tool.guarded_writer(k)
        _, rev7 = k.get("7")
        write({"ticket": "7", "builder": "cap", "rev": rev7})                       # matching rev: one update, builder added, nothing else changed
        self.assertEqual(k.bucket.updates, ["7"])
        self.assertEqual(k.bucket.row("7"), dict(row, builder="cap"))
        n = len(k.bucket.updates)
        with self.assertRaises(kv_ledger.NotChecked) as ctx:                       # the same rev again: the row moved on
            write({"ticket": "7", "builder": "banner", "rev": rev7})
        self.assertIn("changed since the read", str(ctx.exception))
        _, rev8 = k.get("8")
        k.bucket.d["8"] = (k.bucket.d["8"][0], rev8 + 5)                           # another writer moved the revision after the read
        with self.assertRaises(kv_ledger.NotChecked):
            write({"ticket": "8", "builder": "cap", "rev": rev8})
        _, rev9 = k.get("9")
        with self.assertRaises(kv_ledger.NotChecked):                              # a builder is already set: never overwritten
            write({"ticket": "9", "builder": "cap", "rev": rev9})
        with self.assertRaises(kv_ledger.NotChecked):                              # no such row
            write({"ticket": "404", "builder": "cap", "rev": 1})
        self.assertEqual(len(k.bucket.updates), n)                                  # the three refusals wrote nothing
        self.assertEqual(k.bucket.row("9")["builder"], "B9")
        self.assertNotIn("builder", k.bucket.row("8"))


if __name__ == "__main__":
    unittest.main()
