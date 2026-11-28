"""P11 step A2 (docs/p11-cutover/steps.md): the dry import runs on an EMPTY scratch ledger. A dry run on a seeded copy is not A2 and is not expected to exit 0.
Fixtures only: a 33-row list built here and ledgers made in temp folders with the repo's Gateway; not the real export, not the tower's ledger.
Run: cd engine && python3 -m unittest tests.test_p11_a2_empty_ledger"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
DOCS = ENGINE.parent / "docs"
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
ROWS = [{"row": 1700 + n, "title": f"Item {n}", "stage": n % 6, "release": "1.3"} for n in range(33)]
SEEDED = ("1703", "1710", "1725")


class A2EmptyLedger(unittest.TestCase):
    def setUp(self):
        from bifrost import cutover, dume
        self.cutover, self.dume = cutover, dume
        self.dir = tempfile.TemporaryDirectory(prefix="p11-a2-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "scratch.db")
        self.list = os.path.join(self.dir.name, "active-sprint.json")
        Path(self.list).write_text(json.dumps(ROWS), encoding="utf-8")

    def main(self, *extra):
        out = io.StringIO()
        return self.cutover.main([self.path, self.list, *extra], out=out), out.getvalue()

    def files(self):
        return sorted(os.listdir(self.dir.name))

    def seed(self, tickets):
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            for t in tickets:
                res = gw.append({"ticket": t, "seq": 1, "source": "other", "source_id": "x" + t, "stage": 0, "actor": "a", "role": "Engine", "ts": T0,
                                 "event": {"kind": "TICKET_CREATED", "active_sprint": False, "title": "had it"}})
                self.assertEqual(res["status"], "accepted")
        finally:
            gw.close()

    def test_an_empty_scratch_ledger_dry_run_exits_0_with_33_rows_and_0_refused(self):
        self.assertFalse(os.path.exists(self.path))
        before = self.files()
        code, text = self.main()
        self.assertEqual(code, 0, text)
        self.assertIn("dry run: 33 rows, 0 refused, nothing written", text)
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.files(), before)

    def test_expect_33_exits_0_and_expect_32_exits_2_and_writes_nothing(self):
        before = self.files()
        code, text = self.main("--expect", "33")
        self.assertEqual((code, os.path.exists(self.path)), (0, False), text)
        code, text = self.main("--expect", "32")
        self.assertEqual(code, 2, text)
        self.assertIn("expected 32 rows, the list has 33", text)
        code, text = self.main("--expect", "32", "--apply", "--now", str(T0))
        self.assertEqual(code, 2, text)
        self.assertEqual(self.files(), before)

    def test_a_seeded_copy_is_not_a2(self):
        self.seed(SEEDED)
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            before = [tuple(r) for r in gw.con.execute("SELECT * FROM event_log ORDER BY id")], gw.checksum()
        finally:
            gw.close()
        code, text = self.main()
        self.assertEqual(code, 1, text)
        self.assertEqual(text.count("refused:"), len(SEEDED), text)
        self.assertIn(f"dry run: 33 rows, {len(SEEDED)} refused, nothing written", text)
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            after = [tuple(r) for r in gw.con.execute("SELECT * FROM event_log ORDER BY id")], gw.checksum()
        finally:
            gw.close()
        self.assertEqual(after, before)

    def test_the_docs_say_a2_is_on_an_empty_scratch_ledger_and_a_seeded_copy_is_not_a2(self):
        steps = (DOCS / "p11-cutover" / "steps.md").read_text(encoding="utf-8")
        row = [l for l in steps.splitlines() if l.startswith("| A2 ")]
        self.assertEqual(len(row), 1)
        self.assertIn("EMPTY scratch ledger", row[0])
        self.assertIn("a seeded copy is not A2", row[0])
        runbook = (DOCS / "p11-live-steps" / "runbook.md").read_text(encoding="utf-8")
        self.assertIn("A2 is run on an EMPTY scratch ledger", runbook)
        self.assertIn("a seeded copy is not A2", runbook)
        self.assertNotIn("PR 8 held", steps)


if __name__ == "__main__":
    unittest.main()
