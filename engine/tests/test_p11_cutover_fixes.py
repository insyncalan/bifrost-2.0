"""P11 cutover fixes: the ledger path is escaped when it is opened read-only (? # % in a directory name), (P11-12)."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000


def rows(*titles):
    return [{"row": 1701 + n, "title": t} for n, t in enumerate(titles)]


class CutoverFixes(unittest.TestCase):
    def setUp(self):
        from bifrost import cutover
        self.cutover = cutover
        self.dir = tempfile.TemporaryDirectory(prefix="p11f-")
        self.addCleanup(self.dir.cleanup)
        self.list = os.path.join(self.dir.name, "list.json")

    def put(self, rs):
        Path(self.list).write_text(json.dumps(rs), encoding="utf-8")      # ensure_ascii: a lone surrogate is written as \ud800 and read back as one

    def cmd(self, ledger, *more):
        out = io.StringIO()
        return self.cutover.main([ledger, self.list, *more], out=out), out.getvalue()

    def test_a_ledger_path_with_query_fragment_and_percent_works_dry_and_apply(self):
        d = Path(self.dir.name) / "a?b#c%d"
        d.mkdir()
        ledger = str(d / "ledger.db")
        self.put(rows("one", "two", "three"))
        self.assertEqual(self.cmd(ledger, "--apply", "--now", str(T0))[0], 0)
        self.assertTrue(os.path.isfile(ledger))
        code, text = self.cmd(ledger)                                     # the ledger is there now: the dry run opens it read-only
        self.assertEqual(code, 0, text)
        self.assertIn("dry run: 3 rows, 0 refused", text)
        code, text = self.cmd(ledger, "--apply", "--now", str(T0))        # a second apply opens it too, and adds nothing
        self.assertEqual(code, 0, text)
        self.assertIn("0 created, 3 there before", text)
        self.assertEqual(sorted(os.listdir(self.dir.name)), ["a?b#c%d", "list.json"])   # no stray file made by a cut-off path


if __name__ == "__main__":
    unittest.main()
