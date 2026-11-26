"""25-11 13:0x, two survivors of Cap's mutants in bifrost/importer.py (M21088); tests only. (1) the same copy of a row whose stored state names no import (no `imported` on it, or one without its source)
is a duplicate and writes nothing: it is no new import of words seen before. (2) the first refused fact of a row ends its facts: one line in `rejected`, nothing sent after it."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import importer, ledger  # noqa: E402
from test_second_import_25_11 import Case as Base, R2, R7, R8, Stopped  # noqa: E402
from xhelpers import XE  # noqa: E402

TS = 1_700_000_500


class NoImportOnTheState(Base):
    def edit(self, f):
        s = json.loads(self.con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        f(s["context"])
        self.con.execute("UPDATE tickets SET snapshot=?", (json.dumps(s),))

    def all(self):
        return [[tuple(r) for r in self.con.execute(f"SELECT * FROM {t}")] for t in ("events", "tickets", "rejected")]

    def test_the_same_copy_again_is_a_duplicate_and_writes_nothing(self):
        for row in (R2, R7):
            for f in (lambda c: c["imported"].pop("source"), lambda c: c["imported"]["source"].pop("row_sha"), lambda c: c.update(imported=None), lambda c: c.pop("imported"),
                      lambda c: c.update(imported=None, legacy=None)):
                self.setUp()
                self.imp(row)
                self.edit(f)
                was = self.all()
                out = self.imp(row)
                self.assertEqual((out["imported"], out["duplicate"], out["evidence"], out["rejected"]), (0, 1, {}, []), row["stage"])
                self.assertEqual(self.all(), was, row["stage"])

    def test_with_it_the_words_seen_before_are_a_new_import(self):                                 # the other side of the same line (D7)
        self.imp(R2, dict(R2, title="u"))
        out = self.imp(R2)
        self.assertEqual((out["imported"], self.kinds().count("MIGRATED")), (1, 3))


class TheFirstRefusedFact(Base):
    def test_of_a_row_closed_between_its_import_and_its_facts_one_is_refused_and_the_next_is_not_sent(self):
        with self.assertRaises(RuntimeError):
            self.imp(R8, engine=Stopped.Dies("MERGE_FACT_IMPORTED"))
        self.assertIsNotNone(self.s["legacy"])
        self.ok("Head", "CLOSE", close_kind="duplicate", ref="12", reason="same")
        n = self.con.execute("SELECT count(*) FROM rejected").fetchone()[0]
        out = importer.import_rows(self.con, [R8], "c.json", TS, XE, append=True)
        self.assertEqual([(t, why[0].split(":")[0]) for t, why in out["rejected"]], [("9", "evidence MERGE_FACT_IMPORTED")])
        self.assertEqual((len(out["rejected"][0][1]), out["evidence"], out["duplicate"]), (1, {}, 1))
        new = [json.loads(r[0]) for r in self.con.execute("SELECT payload FROM rejected ORDER BY id")][n:]
        self.assertEqual([p["event"]["kind"] for p in new], ["MERGE_FACT_IMPORTED"])
        self.assertEqual(self.kinds(), ["CREATED", "MIGRATED", "CLOSE"])


if __name__ == "__main__":
    unittest.main()
