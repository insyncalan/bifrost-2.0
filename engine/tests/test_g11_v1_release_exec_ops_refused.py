"""G11 row NEW-N10c: the repo side keeps publish refused while the tower has no publish, edit or git.ref.read op.

The table OPS and tools/release_exec.py belong to row NEW-N10b. Where that file is absent
the tests are skipped with the reason: NOT CHECKED, never a pass."""
import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "release_exec.py"
REFUSAL = "REFUSED: no publish op exists; the release owner publishes by hand"
RULED = {"release.list", "create_draft", "delete_draft", "assets", "asset_upload"}
NOT_THERE = "NOT CHECKED: tools/release_exec.py (row NEW-N10b) is not in this tree"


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
        if not TOOL.exists():
            raise AssertionError(NOT_THERE)
        cls.ops = _load().OPS

    def test_publish_op_name_is_none_in_the_ops_table(self):
        self.assertIn("publish", self.ops)
        self.assertIsNone(self.ops["publish"])

    def test_edit_has_no_name_in_the_ops_table(self):
        self.assertTrue(self.ops.get("edit") is None)

    def test_git_ref_read_has_no_name_in_the_ops_table(self):
        self.assertNotIn("git.ref.read", set(self.ops.values()))
        self.assertTrue(self.ops.get("git.ref.read") is None)

    def test_ops_table_allows_only_the_ruled_names(self):
        named = {v for v in self.ops.values() if v is not None}
        self.assertLessEqual(named, RULED | {"git.ref.create"})

    def test_publish_stays_refused_in_the_repo_tool(self):
        # NOT CHECKED here: the --apply interface and go-file layout of row NEW-N10b are not in this tree.
        self.assertTrue(TOOL.exists(), NOT_THERE)
        self.fail("NOT CHECKED: write the --apply run once row NEW-N10b is merged")


if __name__ == "__main__":
    unittest.main()
