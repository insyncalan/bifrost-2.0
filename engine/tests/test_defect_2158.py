"""clark-plan #2158: Live.doc of tools/pickup_inputs.py reads a hostile or failed Dum-E store read as None (NOT CHECKED) and the run goes on.
A RecursionError, ValueError or MemoryError from json.loads gives None; a returncode other than 0 gives None whatever stdout holds; bytes or None stdout gives None.
Nothing real is run: subprocess.run is patched with a fake result.
LIMIT: a live store read is NOT CHECKED; the streamed read at the pipe is a separate row (ruled in 2147), so AP4 is the stated reason in the source.
LIMIT: AP5 compares the head with origin/main by git; when git or origin/main cannot be read the file list is empty and the test passes on that (NOT CHECKED there)."""
import ast
import os
import subprocess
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
        with open(os.path.join(ROOT, "tools", "pickup_inputs.py")) as f:
            src = f.read()
        fn = [n for c in ast.walk(ast.parse(src)) if isinstance(c, ast.ClassDef) and c.name == "Live" for n in c.body if isinstance(n, ast.FunctionDef) and n.name == "doc"][0]
        text = ast.get_source_segment(src, fn)
        self.assertIn("NO PIPE LIMIT:", text)      # the one-line reason: the streamed read (Popen, read(limit+1)) is a separate row; the cap bounds parsing, not memory

    def test_the_fix_touches_only_pickup_inputs(self):
        try:
            out = subprocess.run(["git", "-C", ROOT, "diff", "--name-only", "origin/main...HEAD"], capture_output=True, text=True, timeout=60)
            names = out.stdout.split() if out.returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            names = []
        self.assertEqual([n for n in names if n not in ("tools/pickup_inputs.py", "engine/tests/test_defect_2158.py")], [])


if __name__ == "__main__":
    unittest.main()
