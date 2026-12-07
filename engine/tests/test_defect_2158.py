"""clark-plan #2158: Live.doc of tools/pickup_inputs.py reads a hostile or failed Dum-E store read as None (NOT CHECKED) and the run goes on.
A RecursionError, ValueError or MemoryError from json.loads gives None; a returncode other than 0 gives None whatever stdout holds; bytes or None stdout gives None.
Nothing real is run: subprocess.run is patched with a fake result.
LIMIT: a live store read is NOT CHECKED; the streamed read at the pipe is a separate row (ruled in 2147), so AP4 is the stated reason in the source.
AP5 (only pickup_inputs.py changes) is shown by the PR file list, not by a test: a git-diff test goes red when main moves."""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_inputs as pi  # noqa: E402

NESTED = "[" * 100000 + "]" * 100000


def read(stdout, returncode=0, wo=None):
    """Live.doc("7") with a fake store read"""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "dume_store.py"), "w"):
            pass
        res = types.SimpleNamespace(stdout=stdout, returncode=returncode)
        with mock.patch.object(pi.subprocess, "run", return_value=res):
            return pi.Live(wo=d).doc("7")


class Defect2158(unittest.TestCase):
    def test_a_recursion_error_gives_none_and_the_run_goes_on(self):
        self.assertTrue(len(NESTED) < 8388608)
        self.assertTrue(read(NESTED) is None, "nested input must read None")
        for exc in (RecursionError, ValueError, MemoryError):
            with mock.patch.object(pi.json, "loads", side_effect=exc("x")):
                self.assertTrue(read('{"body": "b"}') is None, exc.__name__)
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "dume_store.py"), "w"):
                pass
            outs = {"7": NESTED, "8": '{"body": "ok"}'}

            def fake(cmd, **kw):
                return types.SimpleNamespace(stdout=outs[cmd[-1]], returncode=0)

            class Src(pi.Live):
                def rows(self):
                    return {}

                def pr_list(self, repo):
                    return {"complete": True, "prs": []}
            with mock.patch.object(pi.subprocess, "run", side_effect=fake):
                files, notes = pi.build(["7", "8"], {}, Src(wo=d), {"bifrost": None, "clark": None})
        self.assertIn("NOT CHECKED: no stored copy of ticket 7", notes)
        self.assertNotIn("7", files["bodies"])
        self.assertEqual(files["bodies"]["8"], "ok")

    def test_a_nonzero_returncode_gives_none(self):
        self.assertTrue(read('{"body": "b"}', returncode=1) is None)
        self.assertEqual(read('{"body": "b"}', returncode=0), {"body": "b"})

    def test_bytes_or_none_stdout_gives_none(self):
        self.assertTrue(read(b'{"body": "b"}') is None)
        self.assertTrue(read(None) is None)

    def test_the_output_is_read_with_a_pipe_limit(self):
        # AP4: the one reason line (no pipe limit, PM ruling). Run the real Live.doc with a stub and check what it does and the one line that states why.
        import inspect
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "dume_store.py"), "w"):
                pass
            res = types.SimpleNamespace(stdout='{"body": "b"}', returncode=0)
            with mock.patch.object(pi.subprocess, "run", return_value=res) as run, mock.patch.object(pi.subprocess, "Popen") as popen:
                got = pi.Live(wo=d).doc("7")
        self.assertEqual(got, {"body": "b"})
        self.assertEqual(run.call_count, 1)        # one buffered read: no streamed read at the pipe
        self.assertEqual(popen.call_count, 0)
        self.assertTrue(run.call_args[1].get("capture_output"))
        lines = inspect.getsource(pi.Live.doc).splitlines()
        reasons = [i for i, ln in enumerate(lines) if "NO PIPE LIMIT:" in ln]
        self.assertEqual(len(reasons), 1, "exactly one reason line in Live.doc")
        self.assertIn("subprocess.run(", lines[reasons[0] - 1])        # the reason sits right under the read it explains
        self.assertIn("streamed read", lines[reasons[0]])

if __name__ == "__main__":
    unittest.main()
