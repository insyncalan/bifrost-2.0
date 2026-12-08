"""Row 2174 (Bifrost 2.0 defect): the heartbeat wrapper.
AP1 an unset or empty BIFROST_HEARTBEATS prints ONE NOT CHECKED line to stderr and keeps the job's exit; AP3 --help writes no beat (and no NOT CHECKED line); AP4 a normal ok run and a failing run still beat as before.
Fakes only: temp files, a fake clock, a stub job; nothing real is run.
LIMIT: AP2 (a dry run of every wrapped job) is NOT built here, see the PR body."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import heartbeat  # noqa: E402

T0 = 1_000_000


def run(fn, path, argv=("tool.py",), exit1_ok=False):
    err = io.StringIO()
    runner = heartbeat.run_exit1_ok if exit1_ok else heartbeat.run
    with mock.patch.object(sys, "argv", list(argv)), contextlib.redirect_stderr(err):
        try:
            code = runner("rework_tick", fn, path, clock=lambda: T0)
            exc = None
        except SystemExit as e:
            code, exc = None, e.code
    return code, exc, err.getvalue()


class Defect2174(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "beats.jsonl")

    def test_an_unset_heartbeat_variable_prints_not_checked(self):      # AP1
        for path in (None, ""):
            with self.subTest(path=path):
                code, _exc, err = run(lambda: 0, path)
                self.assertEqual(code, 0)      # the job's own exit is kept
                self.assertEqual(err.count("NOT CHECKED: BIFROST_HEARTBEATS is not set"), 1, err)
                code, _exc, err = run(lambda: 2, path, exit1_ok=True)
                self.assertEqual(code, 2)
                self.assertEqual(err.count("NOT CHECKED: BIFROST_HEARTBEATS is not set"), 1, err)

    def test_help_writes_no_beat(self):      # AP3
        def help_exit():
            raise SystemExit(0)
        for exit1_ok in (False, True):
            for flag in ("--help", "-h"):
                with self.subTest(exit1_ok=exit1_ok, flag=flag):
                    for path in (self.path, None):
                        _code, exc, err = run(help_exit, path, argv=("tool.py", flag), exit1_ok=exit1_ok)
                        self.assertEqual(exc, 0)
                        self.assertNotIn("NOT CHECKED", err)      # no beat, and no unset-variable line for a usage print
                    self.assertFalse(os.path.exists(self.path))

    def test_normal_runs_still_beat_as_today(self):      # AP4
        run(lambda: 0, self.path)
        run(lambda: 3, self.path)
        self.assertEqual(heartbeat.read(self.path), [{"job": "rework_tick", "ts": T0, "result": "ok"}, {"job": "rework_tick", "ts": T0, "result": "fail"}])
        def plain_exit():
            raise SystemExit(0)
        run(plain_exit, self.path)      # a SystemExit(0) without --help is still an ok beat (existing contract)
        self.assertEqual(heartbeat.read(self.path)[-1]["result"], "ok")


if __name__ == "__main__":
    unittest.main()
