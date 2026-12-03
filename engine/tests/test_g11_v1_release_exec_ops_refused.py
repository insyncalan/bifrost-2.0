"""G11 row NEW-N10c: the repo tool tools/release_exec.py stays read-only; publish, edit and git.ref.read are never run from the repo (R8).

The tool has --apply, --requester and --delete-draft (row NEW-N10b), all behind the apply file and a go file.
These tests pin what must stay absent: no publish, edit or git.ref.read flag or op, and --apply alone does nothing."""
import importlib.util
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "release_exec.py"


def _load():
    spec = importlib.util.spec_from_file_location("release_exec", TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
    return mod


class Refused(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load()
        cls.src = TOOL.read_text(encoding="utf-8")

    def _run(self, argv):
        lines = []
        with tempfile.TemporaryDirectory() as sd:
            rc = self.mod.main(argv + ["--state-dir", sd], out=lines.append)
            left = sorted(os.listdir(sd))
        return rc, lines, left

    def test_apply_without_a_requester_is_not_checked_and_writes_nothing(self):
        rc, lines, left = self._run(["--apply"])
        self.assertEqual(rc, 2)
        self.assertTrue(any(l.startswith("NOT CHECKED: --apply needs --requester") for l in lines))
        self.assertEqual([n for n in left if not n.endswith(".lock")], [])

    def test_publish_edit_and_git_flags_are_not_accepted(self):
        for flag in ("--publish", "--edit", "--git-ref-read", "--create-draft"):
            with self.subTest(flag=flag):
                rc, _, left = self._run([flag])
                self.assertEqual(rc, 1)
                self.assertEqual(left, [])

    def test_source_has_no_publish_edit_or_git_ref_read_op(self):
        code = "\n".join(l for l in self.src.splitlines() if not l.lstrip().startswith("#"))
        for word in (r"git\.ref\.read", r"gh release (edit|publish)", r"--draft=false", r"\bgit (push|tag|fetch)\b"):
            with self.subTest(word=word):
                self.assertIsNone(re.search(word, code), word)

    def test_a_run_with_no_send_file_writes_nothing(self):
        rc, lines, left = self._run([])
        self.assertEqual(rc, 0)
        self.assertEqual(left, [] if not any(n.endswith(".lock") for n in left) else [n for n in left if n.endswith(".lock")])
        self.assertTrue(any("nothing to do" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
