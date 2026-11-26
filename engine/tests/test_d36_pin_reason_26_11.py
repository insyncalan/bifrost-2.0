"""26-11, DECISIONS 36 = A (Jarvis 26-11 07:38, WO-M22720, Bifrost HEAD): "the importer rejects the row, gives the reason, and lists it; no silent skip, no partial import of that row."
For a row of the copy whose pin OBJECT has an empty, missing or blank reason (none, "", blanks; {} is a pin object with no reason: the machine stores it as a pin, core.mjs:1128):
the row is REJECTED with its reason words, counted in the rejected count, listed (REJECTED line; verify lists it as never imported), none of it is stored (no event of that row), the other rows are
imported, and the CLI exits 1 as for any rejected row.
DECISIONS 36 (Jarvis 26-11 08:06, WO-M22751): "a pin row with an empty reason, and a non-object pin, are both rejected and listed with the reason (same as N2 = A); no silent skip."
NotAnObject: a pin the machine takes as a pin (any value JS reads as true, core.mjs:1128 `L.pin ? ...`) that is no object ("yes", "0", 5, 2.5, True, ["k"], [] ) rejects the row in the same way, with its own
words; None, False, 0, 0.0 and "" are no pin (the machine stores none) and import as before.
WholeRow (Jarvis 26-11 08:13, WO-M22770 (3)): "Nested-99 partial import: reject the whole row, no partial import." One row is one unit: an event of it the machine refuses after another of
it was stored takes the whole row back (none of its events, no tickets row); it is listed REJECTED with the machine's reason. NOT here: a reason that is no text and not empty (5) is kept."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import common, db, importer, ledger  # noqa: E402
from xhelpers import XE  # noqa: E402

TS = 1_700_000_000
BASE = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x", "stage": 2}
OTHER = dict(BASE, row=10, title="u")
EMPTY = (({"by": "w", "stage": 2, "ts": 5}, "missing"), ({"by": "w", "reason": None, "stage": 2, "ts": 5}, "None"), ({"by": "w", "reason": "", "stage": 2, "ts": 5}, "''"),
         ({"by": "w", "reason": "   ", "stage": 2, "ts": 5}, "'   '"), ({"by": "w", "reason": "\t\n", "stage": 2, "ts": 5}, "'\\t\\n'"), ({}, "missing"))


def words(shown):
    return "the pin has no reason (%s): a pin is imported only with its reason (DECISIONS 36)" % shown


def not_object(pin):
    return "the pin is not an object (%r): a pin is imported only as an object with its reason (DECISIONS 36)" % (pin,)


NOT_OBJECT = ("yes", "0", " ", 5, 2.5, -1, True, ["k"], [], [{"reason": "k"}])


def fresh():
    return db.migrate(db.connect())


def events_of(con, ticket):
    return con.execute("SELECT COUNT(*) FROM events WHERE ticket=?", (ticket,)).fetchone()[0]


class Rejected(unittest.TestCase):
    def test_the_row_is_rejected_with_its_reason_and_nothing_of_it_is_stored(self):
        for pin, shown in EMPTY:
            with self.subTest(pin=pin):
                con = fresh()
                out = importer.import_rows(con, [dict(BASE, pin=pin), OTHER], "c.json", TS, XE)
                self.assertEqual((out["imported"], out["duplicate"], out["rejected"], out["skipped"]), (1, 0, [("9", [words(shown)])], []))
                self.assertEqual((events_of(con, "9"), con.execute("SELECT COUNT(*) FROM tickets WHERE ticket='9'").fetchone()[0]), (0, 0))
                self.assertEqual((events_of(con, "10"), con.execute("SELECT COUNT(*) FROM tickets WHERE ticket='10'").fetchone()[0]), (2, 1))

    def test_check_gives_the_reason_with_the_other_reasons(self):
        self.assertEqual(importer.check(dict(BASE, pin={"reason": " "})), ("9", [words("' '")]))
        self.assertEqual(importer.check(dict(BASE, stage=9, pin={"reason": ""})), ("9", ["stage 9 is not a whole number from 0 to 8", words("''")]))

    def test_verify_lists_the_rejected_row_as_never_imported(self):
        for pin, shown in EMPTY:
            with self.subTest(pin=pin):
                con = fresh()
                rows = [dict(BASE, pin=pin), OTHER]
                importer.import_rows(con, rows, "c.json", TS, XE)
                self.assertEqual(importer.verify(con, rows, XE)["mismatches"], [(9, "row", words(shown), "never imported")])      # verify names a rejected row by its id as the copy has it (importer.py verify, unchanged)

    def test_a_later_copy_with_an_empty_reason_adds_nothing_to_a_row_imported_before(self):
        con = fresh()
        good = dict(BASE, pin={"by": "w", "reason": "k", "stage": 2, "ts": 5})
        self.assertEqual(importer.import_rows(con, [good], "c.json", TS, XE)["rejected"], [])
        before = con.execute("SELECT seq, event FROM events ORDER BY seq").fetchall()
        out = importer.import_rows(con, [dict(good, pin={"by": "w", "reason": "", "stage": 2, "ts": 5}, title="changed")], "c.json", TS + 5, XE, append=True)
        self.assertEqual((out["imported"], out["rejected"]), (0, [("9", [words("''")])]))
        self.assertEqual(con.execute("SELECT seq, event FROM events ORDER BY seq").fetchall(), before)

    def test_a_pin_with_a_reason_is_imported_as_before(self):
        for reason in ("k", " k "):
            with self.subTest(reason=reason):
                con = fresh()
                out = importer.import_rows(con, [dict(BASE, pin={"by": "w", "reason": reason, "stage": 2, "ts": 5})], "c.json", TS, XE)
                self.assertEqual((out["imported"], out["rejected"]), (1, []))
                pinned = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='9'").fetchone()[0])["context"]["pinned"]
                self.assertEqual(pinned["reason"], reason)

    def test_no_pin_is_no_reject(self):
        for pin in (None, False, 0, ""):
            with self.subTest(pin=pin):
                out = importer.import_rows(fresh(), [dict(BASE, pin=pin)], "c.json", TS, XE)
                self.assertEqual((out["imported"], out["rejected"]), (1, []))


class NotAnObject(unittest.TestCase):
    """DECISIONS 36 (Jarvis 26-11 08:06, WO-M22751): a non-object pin rejects the row, listed with its reason; no silent skip."""

    def test_the_row_is_rejected_with_its_reason_and_nothing_of_it_is_stored(self):
        for pin in NOT_OBJECT:
            with self.subTest(pin=pin):
                con = fresh()
                out = importer.import_rows(con, [dict(BASE, pin=pin), OTHER], "c.json", TS, XE)
                self.assertEqual((out["imported"], out["duplicate"], out["rejected"], out["skipped"]), (1, 0, [("9", [not_object(pin)])], []))
                self.assertEqual((events_of(con, "9"), con.execute("SELECT COUNT(*) FROM tickets WHERE ticket='9'").fetchone()[0]), (0, 0))
                self.assertEqual((events_of(con, "10"), con.execute("SELECT COUNT(*) FROM tickets WHERE ticket='10'").fetchone()[0]), (2, 1))

    def test_check_gives_the_reason_with_the_other_reasons(self):
        self.assertEqual(importer.check(dict(BASE, pin="yes")), ("9", [not_object("yes")]))
        self.assertEqual(importer.check(dict(BASE, stage=9, pin=True)), ("9", ["stage 9 is not a whole number from 0 to 8", not_object(True)]))

    def test_verify_lists_the_rejected_row_as_never_imported(self):
        for pin in NOT_OBJECT:
            with self.subTest(pin=pin):
                con = fresh()
                rows = [dict(BASE, pin=pin), OTHER]
                importer.import_rows(con, rows, "c.json", TS, XE)
                self.assertEqual(importer.verify(con, rows, XE)["mismatches"], [(9, "row", not_object(pin), "never imported")])

    def test_a_later_copy_with_a_non_object_pin_adds_nothing_to_a_row_imported_before(self):
        con = fresh()
        good = dict(BASE, pin={"by": "w", "reason": "k", "stage": 2, "ts": 5})
        self.assertEqual(importer.import_rows(con, [good], "c.json", TS, XE)["rejected"], [])
        before = con.execute("SELECT seq, event FROM events ORDER BY seq").fetchall()
        out = importer.import_rows(con, [dict(good, pin="yes", title="changed")], "c.json", TS + 5, XE, append=True)
        self.assertEqual((out["imported"], out["rejected"]), (0, [("9", [not_object("yes")])]))
        self.assertEqual(con.execute("SELECT seq, event FROM events ORDER BY seq").fetchall(), before)

    def test_no_pin_is_no_reject(self):
        for pin in (None, False, 0, 0.0, ""):
            with self.subTest(pin=pin):
                con = fresh()
                out = importer.import_rows(con, [dict(BASE, pin=pin)], "c.json", TS, XE)
                self.assertEqual((out["imported"], out["rejected"]), (1, []))
                self.assertIsNone(json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='9'").fetchone()[0])["context"]["pinned"])

    def test_the_cli_exits_1_and_lists_it_dry_run_and_apply(self):
        with tempfile.TemporaryDirectory() as d:
            path, dbf = os.path.join(d, "rows.json"), os.path.join(d, "new.db")
            Path(path).write_text(json.dumps([dict(BASE, pin=5), OTHER]), encoding="utf-8")
            for argv, head in (((), "DRY RUN"), (("--apply",), "IMPORTED")):
                with self.subTest(argv=argv):
                    lines = []
                    rc = importer.main([path, "--db", dbf, *argv], out=lines.append)
                    self.assertEqual((rc, lines[0]), (1, "%s 2 rows read: 1 imported, 0 duplicate, 1 rejected, 0 skipped (no real release)" % head), lines)
                    self.assertEqual([x for x in lines if x.startswith("  REJECTED")], ["  REJECTED row 9: " + not_object(5)])
                    self.assertIn("  MISMATCH row 9 row: old %r, new 'never imported'" % not_object(5), lines)
            con = db.connect(dbf)
            self.assertEqual((events_of(con, "9"), events_of(con, "10")), (0, 2))
            con.close()


class Command(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.dir.name, "new.db")

    def tearDown(self):
        self.dir.cleanup()

    def main(self, rows, *argv):
        path = os.path.join(self.dir.name, "rows.json")
        Path(path).write_text(json.dumps(rows), encoding="utf-8")
        lines = []
        return importer.main([path, "--db", self.db, *argv], out=lines.append), lines

    def test_exit_1_the_count_and_the_rejected_line_dry_run_and_apply(self):
        for argv, head in (((), "DRY RUN"), (("--apply",), "IMPORTED")):
            with self.subTest(argv=argv):
                rc, lines = self.main([dict(BASE, pin={"by": "w", "reason": "  ", "stage": 2}), OTHER], *argv)
                self.assertEqual((rc, lines[0]), (1, "%s 2 rows read: 1 imported, 0 duplicate, 1 rejected, 0 skipped (no real release)" % head), lines)
                self.assertEqual([x for x in lines if x.startswith("  REJECTED")], ["  REJECTED row 9: " + words("'  '")])
                self.assertIn("  MISMATCH row 9 row: old %r, new 'never imported'" % words("'  '"), lines)
        con = db.connect(self.db)
        self.assertEqual((events_of(con, "9"), events_of(con, "10")), (0, 2))
        con.close()


def deep(n):
    x = "x"
    for _ in range(n):
        x = {"a": x}
    return x


class Refuses:
    """An engine that refuses one kind of event, as the machine refuses (common.Rejected), and takes the rest as XE does."""
    versions = XE.versions

    def __init__(self, kind):
        self.kind = kind

    def decide(self, s, by, ev, ts, **k):
        if ev["kind"] == self.kind:
            raise common.Rejected("refused here: %s" % self.kind)
        return XE.decide(s, by, ev, ts, **k)


class WholeRow(unittest.TestCase):
    """DECISIONS 36 (Jarvis 26-11 08:13, WO-M22770 (3)): "Nested-99 partial import: reject the whole row, no partial import." A row that passes check() but whose event is refused by the
    machine AFTER an earlier event of the same row was stored (nested 99 deep in src: CREATED stored, MIGRATED refused at the door, 'nested more than 100 deep'; or a refused fact after
    CREATED and MIGRATED) is one unit: none of its events and no tickets row is stored, it is listed REJECTED with the machine's refusal reason, and the CLI exits 1. The machine's own
    refusal record (table `rejected`) stays, as before."""
    DEEP = dict(BASE, src=deep(99))

    def kinds(self, con, ticket):
        return [json.loads(e)["kind"] for (e,) in con.execute("SELECT event FROM events WHERE ticket=? ORDER BY seq", (ticket,))]

    def tickets(self, con, ticket):
        return con.execute("SELECT COUNT(*) FROM tickets WHERE ticket=?", (ticket,)).fetchone()[0]

    def test_nested_99_passes_check_and_is_refused_at_the_door(self):
        self.assertEqual(importer.check(self.DEEP), ("9", []))

    def test_nested_99_nothing_of_the_row_is_stored_and_it_is_rejected_with_the_door_reason(self):
        con, stored = fresh(), []
        out = importer.import_rows(con, [self.DEEP, OTHER], "c.json", TS, XE, stored=stored)
        self.assertEqual([r for r, _ in out["rejected"]], ["9"], out["rejected"])
        self.assertEqual(len(out["rejected"][0][1]), 1, out["rejected"])
        self.assertIn("nested more than 100 deep", out["rejected"][0][1][0])
        self.assertEqual((out["imported"], out["duplicate"], out["skipped"], out["evidence"]), (1, 0, [], {}))
        self.assertEqual((self.kinds(con, "9"), self.tickets(con, "9")), ([], 0))
        self.assertEqual((self.kinds(con, "10"), self.tickets(con, "10")), (["CREATED", "MIGRATED"], 1))
        self.assertEqual(stored, [s for (s,) in con.execute("SELECT seq FROM events ORDER BY seq")])
        rej = [(t, "'kind': 'MIGRATED'" in p, why) for t, p, why in con.execute("SELECT ticket, payload, reason FROM rejected")]      # (too deep to keep as JSON: the door keeps its repr)
        self.assertEqual([(t, k) for t, k, _ in rej], [("9", True)])
        self.assertIn("nested more than 100 deep", rej[0][2])

    def test_a_fact_refused_after_created_and_migrated_takes_the_whole_row_back(self):
        for row, kind in ((dict(BASE, stage=7, pr=5), "MERGE_FACT_IMPORTED"), (dict(BASE, stage=8, pr=5, tagged=True), "RELEASE_FACT_IMPORTED")):
            with self.subTest(kind=kind, stage=row["stage"]):
                con = fresh()
                out = importer.import_rows(con, [row, OTHER], "c.json", TS, Refuses(kind))
                self.assertEqual(out["rejected"], [("9", ["evidence %s: refused here: %s" % (kind, kind)])])
                self.assertEqual((out["imported"], out["duplicate"], out["evidence"], out["no_full_evidence"]), (1, 0, {}, []))
                self.assertEqual((self.kinds(con, "9"), self.tickets(con, "9")), ([], 0))
                self.assertEqual((self.kinds(con, "10"), self.tickets(con, "10")), (["CREATED", "MIGRATED"], 1))
                self.assertEqual([(t, json.loads(p)["event"]["kind"]) for t, p in con.execute("SELECT ticket, payload FROM rejected")], [("9", kind)])

    def test_verify_lists_it_as_never_imported(self):
        con = fresh()
        importer.import_rows(con, [self.DEEP, OTHER], "c.json", TS, XE)
        self.assertEqual([m for m in importer.verify(con, [self.DEEP, OTHER], XE)["mismatches"]], [("9", "row", "in the copy", "never imported")])

    def test_a_row_stored_before_keeps_what_it_had(self):
        con = fresh()
        importer.import_rows(con, [BASE], "c.json", TS, XE)
        was = self.kinds(con, "9")
        out = importer.import_rows(con, [self.DEEP], "c.json", TS + 1, XE, append=True)
        self.assertEqual(([r for r, _ in out["rejected"]], out["imported"], self.kinds(con, "9"), self.tickets(con, "9")), (["9"], 0, was, 1))

    def test_a_stop_keeps_what_was_stored_and_no_half_event(self):
        """A stop is no refusal (D6, as before): the CREATED stored before it stays; the event the stop came in (written, then the error) is taken back by submit, as before."""
        real = ledger._write

        def dies(con, t, by, event, *a):
            seq = real(con, t, by, event, *a)
            if event.get("kind") == "MIGRATED":
                raise sqlite3.OperationalError("disk I/O error")
            return seq
        con, stored = fresh(), []
        with mock.patch.object(ledger, "_write", dies), self.assertRaises(sqlite3.OperationalError):
            importer.import_rows(con, [BASE], "c.json", TS, XE, stored=stored)
        self.assertFalse(con.in_transaction)
        self.assertEqual((self.kinds(con, "9"), self.tickets(con, "9")), (["CREATED"], 1))
        self.assertEqual(stored, [s for (s,) in con.execute("SELECT seq FROM events ORDER BY seq")])

    def test_the_cli_exits_1_and_apply_stores_nothing_of_it(self):
        with tempfile.TemporaryDirectory() as d:
            path, dbf = os.path.join(d, "rows.json"), os.path.join(d, "new.db")
            Path(path).write_text(json.dumps([self.DEEP, OTHER]), encoding="utf-8")
            with mock.patch.object(importer, "XEngine", lambda: XE):
                for argv, head in (((), "DRY RUN"), (("--apply",), "IMPORTED")):
                    with self.subTest(argv=argv):
                        lines = []
                        rc = importer.main([path, "--db", dbf, *argv], out=lines.append)
                        self.assertEqual((rc, lines[0]), (1, "%s 2 rows read: 1 imported, 0 duplicate, 1 rejected, 0 skipped (no real release)" % head), lines)
                        rej = [x for x in lines if x.startswith("  REJECTED")]
                        self.assertEqual((len(rej), rej[0].startswith("  REJECTED row 9: "), "nested more than 100 deep" in rej[0]), (1, True, True), rej)
                        self.assertIn("  MISMATCH row 9 row: old 'in the copy', new 'never imported'", lines)
            con = db.connect(dbf)
            self.assertEqual((self.kinds(con, "9"), self.tickets(con, "9"), self.kinds(con, "10")), ([], 0, ["CREATED", "MIGRATED"]))
            con.close()


if __name__ == "__main__":
    unittest.main()
