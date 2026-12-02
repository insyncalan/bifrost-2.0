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


def bfile(tmp, names=("B1", "B2")):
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
        kv = FakeKV({"1901": {"stage": 1}})
        code, out, _ = run(["1901", "--builders", self.b], kvl=kv, write=calls.append, notify=lambda i: None, picked=["1901"])
        self.assertEqual((code, calls), (0, []))
        rep = json.loads(out)
        self.assertEqual(len(rep["assigned"]), 1)
        self.assertIs(rep["shadow"], True)
        code, out, _ = run(["1901", "--builders", self.b, "--apply"], kvl=FakeKV({"1901": {"stage": 1}}), write=calls.append, notify=lambda i: None, picked=["1901"])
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
        code, out, _ = run(["1901", "--builders", self.b, "--apply"], kvl=FakeKV({"1901": {"stage": 1}}), write=calls.append, picked=["1901"])
        self.assertEqual((code, calls), (2, []))
        self.assertIn("NOT CHECKED", out)

    def test_missing_builder_file_is_exit_2(self):
        code, out, err = run(["1901", "--builders", self.d.name + "/nope.json"], kvl=FakeKV({"1901": {"stage": 1}}), picked=["1901"])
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
            run(["1901", "--builders", bfile(d), "--apply"], kvl=FakeKV({"1901": {"stage": 1}}), write=calls.append, notify=lambda i: None, picked=["1901"])
        self.assertEqual(set(calls[0]), {"ticket", "builder", "rev"})


if __name__ == "__main__":
    unittest.main()
