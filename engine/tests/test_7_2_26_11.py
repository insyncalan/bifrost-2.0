"""26-11, box 7.2 (build plan line 140, unticked by W1: "verify does not compare title or src (importer.py:246-261)"). importer.verify lists, field by field:
C1 a title of the copy that is not the title the row's import recorded (the MIGRATED event whose row_sha the replayed state names: the state holds no title);
C2 a src of the copy that is not the replayed state's imported.src;
C3 a pin OBJECT with an empty reason (none, "", blanks, {}): since DECISIONS 36 = A (Jarvis 26-11 07:38) the row is REJECTED with its reason and verify lists it as never imported (was: imported and listed as pin.reason).
NOT here (needs a ruling, DECISIONS items 1 and 2, the Human): an event that no longer folds stops verify."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer  # noqa: E402
from xhelpers import XE  # noqa: E402
from test_importer_7_1_7_2 import ROWS  # noqa: E402

TS = 1_700_000_000
BASE = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "stage": 2}


def fresh():
    return db.migrate(db.connect())


def imported(*rows):
    con = fresh()
    out = importer.import_rows(con, list(rows), "c.json", TS, XE)
    assert out["rejected"] == [], out["rejected"]
    return con


def lines(con, rows, field):
    return [m for m in importer.verify(con, list(rows), XE)["mismatches"] if m[1] == field]


class TitleAndSrc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con = imported(*ROWS)

    def test_an_unchanged_copy_lists_no_title_and_no_src(self):
        v = importer.verify(self.con, ROWS, XE)
        self.assertEqual([m for m in v["mismatches"] if m[1] in ("title", "src")], [])

    def test_a_changed_title_is_listed_once_with_both_values(self):
        changed = [dict(r) for r in ROWS[:30]]
        changed[4]["title"] = "another title"
        got = [m for m in importer.verify(self.con, changed + ROWS[30:], XE)["mismatches"] if m[1] in ("title", "src")]
        self.assertEqual(got, [(str(ROWS[4]["row"]), "title", "another title", ROWS[4]["title"])])

    def test_a_changed_src_is_listed_once_with_both_values(self):
        changed = [dict(r) for r in ROWS[:30]]
        changed[7]["src"] = "src never seen"
        got = [m for m in importer.verify(self.con, changed + ROWS[30:], XE)["mismatches"] if m[1] in ("title", "src")]
        self.assertEqual(got, [(str(ROWS[7]["row"]), "src", "src never seen", ROWS[7]["src"])])


class TitleAndSrcPresentOrNot(unittest.TestCase):
    def test_a_title_or_src_added_or_taken_away_is_listed(self):
        bare = {k: v for k, v in BASE.items() if k not in ("title", "src")}
        con = imported(bare)
        self.assertEqual(lines(con, [bare], "title") + lines(con, [bare], "src"), [])
        self.assertEqual(lines(con, [dict(bare, title="new")], "title"), [("9", "title", "new", None)])
        self.assertEqual(lines(con, [dict(bare, src="new")], "src"), [("9", "src", "new", None)])
        con = imported(BASE)
        self.assertEqual(lines(con, [bare], "title"), [("9", "title", None, "t")])
        self.assertEqual(lines(con, [bare], "src"), [("9", "src", None, "x")])

    def test_after_a_second_import_the_new_title_is_the_one_compared(self):
        con = imported(BASE)
        importer.import_rows(con, [dict(BASE, title="u", src="y")], "c.json", TS + 5, XE, append=True)
        self.assertEqual(lines(con, [dict(BASE, title="u", src="y")], "title") + lines(con, [dict(BASE, title="u", src="y")], "src"), [])
        self.assertEqual(lines(con, [BASE], "title"), [("9", "title", "t", "u")])
        self.assertEqual(lines(con, [BASE], "src"), [("9", "src", "x", "y")])

    def test_the_title_compared_is_of_the_import_the_state_is_in(self):
        """C3 of 25-11: the same words imported again after a change come back as the import the row is in; the title compared is that one, not of the import in between."""
        con = imported(BASE)
        importer.import_rows(con, [dict(BASE, title="u")], "c.json", TS + 5, XE, append=True)
        importer.import_rows(con, [BASE], "c.json", TS + 9, XE, append=True)
        self.assertEqual(lines(con, [BASE], "title"), [])
        self.assertEqual(lines(con, [dict(BASE, title="u")], "title"), [("9", "title", "u", "t")])


class PinWithEmptyReason(unittest.TestCase):
    def test_a_pin_object_with_no_reason_is_listed(self):
        for pin, shown in (({"by": "w", "stage": 2, "ts": 5}, "missing"), ({"by": "w", "reason": "", "stage": 2, "ts": 5}, "''"), ({"by": "w", "reason": "   ", "stage": 2, "ts": 5}, "'   '")):
            with self.subTest(pin=pin):
                row = dict(BASE, pin=pin)
                con = fresh()
                why = "the pin has no reason (%s): a pin is imported only with its reason (DECISIONS 36)" % shown
                self.assertEqual(importer.import_rows(con, [row], "c.json", TS, XE)["rejected"], [("9", [why])])      # moved with DECISIONS 36 = A (Jarvis 26-11 07:38): was imported(row) with rejected == [] and the pin kept (stored not None)
                self.assertEqual((con.execute("SELECT COUNT(*) FROM events WHERE ticket='9'").fetchone()[0], importer.verify(con, [row], XE)["mismatches"]), (0, [(9, "row", why, "never imported")]))      # moved with DECISIONS 36 = A (Jarvis 26-11 07:38): was lines(con, [row], "pin.reason") == [("9", "pin.reason", old, stored["reason"])]

    def test_an_empty_pin_object_was_listed_already_as_pin(self):
        """{} is no pin to the copy (bool) but a pin to the machine (core.mjs: L.pin ? ...): it is a pin object with no reason, rejected by DECISIONS 36 = A."""
        row = dict(BASE, pin={})
        con = fresh()
        why = "the pin has no reason (missing): a pin is imported only with its reason (DECISIONS 36)"
        self.assertEqual(importer.import_rows(con, [row], "c.json", TS, XE)["rejected"], [("9", [why])])      # moved with DECISIONS 36 = A (Jarvis 26-11 07:38): was imported(row) with rejected == []
        self.assertEqual(importer.verify(con, [row], XE)["mismatches"], [(9, "row", why, "never imported")])      # moved with DECISIONS 36 = A (Jarvis 26-11 07:38): was [m[:3] for m in mismatches] == [("9", "pin", {})]

    def test_a_pin_with_a_reason_lists_nothing(self):
        row = dict(BASE, pin={"by": "w", "reason": "k", "stage": 2, "ts": 5})
        con = imported(row)
        self.assertEqual(importer.verify(con, [row], XE)["mismatches"], [])

    def test_a_pin_that_is_no_object_keeps_its_one_line(self):
        row = dict(BASE, pin="yes")
        con = fresh()
        why = "the pin is not an object ('yes'): a pin is imported only as an object with its reason (DECISIONS 36)"
        self.assertEqual(importer.import_rows(con, [row], "c.json", TS, XE)["rejected"], [("9", [why])])      # moved with DECISIONS 36 (Jarvis 26-11 08:06): was imported(row) with rejected == []
        self.assertEqual(importer.verify(con, [row], XE)["mismatches"], [(9, "row", why, "never imported")])      # moved with DECISIONS 36 (Jarvis 26-11 08:06): was [m[:3] for m in mismatches] == [("9", "pin", "yes")]

    def test_a_changed_reason_against_an_empty_stored_one_is_one_line(self):
        con = fresh()
        out = importer.import_rows(con, [dict(BASE, pin={"by": "w", "stage": 2, "ts": 5})], "c.json", TS, XE)
        self.assertEqual(out["rejected"], [("9", ["the pin has no reason (missing): a pin is imported only with its reason (DECISIONS 36)"])])      # moved with DECISIONS 36 = A (Jarvis 26-11 07:38): was imported(row) with rejected == [] (an empty reason stored)
        self.assertEqual(importer.verify(con, [dict(BASE, pin={"by": "w", "reason": "z", "stage": 2, "ts": 5})], XE)["mismatches"], [("9", "row", "in the copy", "never imported")])      # moved with DECISIONS 36 = A (Jarvis 26-11 07:38): was lines(con, [row z], "pin.reason") == [("9", "pin.reason", "z", "")]


if __name__ == "__main__":
    unittest.main()
