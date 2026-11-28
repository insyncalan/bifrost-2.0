"""P11-10 (d) and (e), the part of the 7.2 run on the old rows that does not depend on which module runs the compare: the input gate and the row accounting
(engine/tools/old_rows.py). Tests build their own fixture file; one test reads the real file and is NOT CHECKED (skipped with that text) when it is absent.
Nothing here imports or names the module that produces a compare result; the result is the plain dict of the P11-09 report (imported, duplicate, rejected,
skipped). Left out on purpose: P11-10 (f) and (g), and the assertion that a real compare run's count line says rows_read = N (all need the compare)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "tools"))

REAL = "/home/creaite/bifrost2/inputs/ledger-rows.json"


def row(n, stage=8, **more):
    d = {"row": n, "stage": stage, "title": "fictional row %d" % n, "release": "v9.9"}
    d.update(more)
    return d


def rows_file(tmp, rows, name="ledger-rows.json"):
    p = Path(tmp) / name
    p.write_text(json.dumps(rows))
    return p


def result(imported=0, duplicate=0, rejected=(), skipped=()):
    return {"imported": imported, "duplicate": duplicate, "rejected": [(r, "impossible stage") for r in rejected],
            "skipped": [(r, "no real release") for r in skipped], "mismatches": [], "rebuilt_equal": True}


class Base(unittest.TestCase):
    def setUp(self):
        import old_rows
        self.tool = old_rows
        self.tmp = tempfile.TemporaryDirectory(prefix="p11-10-")
        self.addCleanup(self.tmp.cleanup)


class InputGate(Base):
    def test_7_2_input_count_keys_and_stage_counts_come_from_the_file(self):
        rows = {str(n): row(n, stage) for n, stage in [(2001, 0), (2002, 8), (2003, 8), (2004, 3), (2005, 7), (2006, 8)]}
        got = self.tool.summary(self.tool.load(rows_file(self.tmp.name, rows)))
        self.assertEqual(got, {"n": 6, "stage_counts": {0: 1, 3: 1, 7: 1, 8: 3}})
        self.assertEqual(sum(got["stage_counts"].values()), got["n"])

    def test_7_2_input_absent_is_not_checked_with_the_path_in_the_message(self):
        gone = Path(self.tmp.name) / "nope.json"
        with self.assertRaises(self.tool.InputMissing) as cm:
            self.tool.load(gone)
        self.assertEqual(str(cm.exception), "NOT CHECKED: input missing: %s" % gone)
        self.assertIsInstance(cm.exception, FileNotFoundError)

    def test_7_2_input_that_is_not_valid_json_is_not_checked_with_the_path_in_the_message(self):
        for name, text in (("empty.json", ""), ("truncated.json", '{"1": {"row": 1, "stage"'), ("text.json", "not json")):
            p = Path(self.tmp.name) / name
            p.write_text(text)
            with self.assertRaises(self.tool.InputNotJson, msg=name) as cm:
                self.tool.load(p)
            self.assertEqual(str(cm.exception), "NOT CHECKED: input is not valid JSON: %s" % p)

    def test_7_2_valid_json_of_the_wrong_shape_loads_and_summary_refuses_it(self):
        p = Path(self.tmp.name) / "scalar.json"
        p.write_text("3")
        with self.assertRaises(ValueError) as cm:
            self.tool.summary(self.tool.load(p))
        self.assertEqual(str(cm.exception), "input is not a dict of rows: int")

    def test_7_2_input_that_is_not_a_dict_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.summary(self.tool.load(rows_file(self.tmp.name, [row(1)])))
        self.assertEqual(str(cm.exception), "input is not a dict of rows: list")

    def test_7_2_a_value_that_is_not_a_dict_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.summary({"1": row(1), "2": "x"})
        self.assertEqual(str(cm.exception), "row key 2: value is not a dict: str")

    def test_7_2_a_row_with_another_key_set_is_refused_and_both_sets_are_shown(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.summary({"1": row(1), "2": row(2, extra=1)})
        self.assertEqual(str(cm.exception), "row key 2: keys differ from the first row: extra")

    def test_7_2_a_row_with_a_missing_key_is_refused(self):
        odd = row(2)
        del odd["title"]
        with self.assertRaises(ValueError) as cm:
            self.tool.summary({"1": row(1), "2": odd})
        self.assertEqual(str(cm.exception), "row key 2: keys differ from the first row: title")

    def test_7_2_the_row_field_must_equal_the_key(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.summary({"1": row(1), "2": row(3)})
        self.assertEqual(str(cm.exception), "row key 2: row field is 3")

    def test_7_2_stage_must_be_an_int_and_not_a_bool(self):
        for bad in ("8", 8.0, None, True):
            with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                self.tool.summary({"1": row(1), "2": row(2, stage=bad)})
            self.assertEqual(str(cm.exception), "row key 2: stage is not an int: %s" % type(bad).__name__)

    def test_7_2_an_empty_input_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.summary({})
        self.assertEqual(str(cm.exception), "input has no rows")

    def test_7_2_a_directory_as_input_is_not_checked_as_not_a_file(self):
        with self.assertRaises(self.tool.InputNotFile) as cm:
            self.tool.load(self.tmp.name)
        self.assertEqual(str(cm.exception), "NOT CHECKED: input is not a file: %s" % self.tmp.name)

    def test_7_2_input_that_is_not_utf8_is_not_checked_with_the_path_in_the_message(self):
        p = Path(self.tmp.name) / "latin.json"
        p.write_bytes(b'{"1": {"title": "caf\xe9"}}')
        with self.assertRaises(self.tool.InputNotJson) as cm:
            self.tool.load(p)
        self.assertEqual(str(cm.exception), "NOT CHECKED: input is not UTF-8 text: %s" % p)

    def test_7_2_a_first_value_that_is_not_a_dict_is_refused_not_a_raw_error(self):
        for bad in (3, None):
            with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                self.tool.summary({"1": bad})
            self.assertEqual(str(cm.exception), "row key 1: value is not a dict: %s" % type(bad).__name__)

    def test_7_2_a_row_without_the_row_or_stage_key_is_refused_not_a_raw_error(self):
        for missing in ("row", "stage"):
            odd = row(1)
            del odd[missing]
            with self.assertRaises(ValueError, msg=missing) as cm:
                self.tool.summary({"1": odd})
            self.assertEqual(str(cm.exception), "row key 1: missing required key: %s" % missing)
        with self.assertRaises(ValueError) as cm:
            self.tool.summary({"1": {}})
        self.assertEqual(str(cm.exception), "row key 1: missing required key: row")

    def test_7_2_the_real_input_file_loads_and_is_consistent(self):
        try:
            rows = self.tool.load(REAL)
        except self.tool.InputMissing as e:
            print("NOT CHECKED: real input file absent: %s" % REAL, file=sys.stderr)
            self.skipTest("NOT CHECKED: real input file absent: %s" % REAL)
        got = self.tool.summary(rows)
        self.assertEqual(got["n"], len(rows))
        self.assertEqual(sum(got["stage_counts"].values()), len(rows))


class Accounting(Base):
    def test_7_2_every_row_read_is_accounted_for(self):
        got = self.tool.account(20, result(imported=10, duplicate=4, rejected=[1], skipped=[2, 3, 4, 5, 6]))
        self.assertEqual(got, {"rows_read": 20, "compared": 15, "skipped": 5, "rejected": 1})

    def test_7_2_rows_not_accounted_for_are_refused_with_the_difference(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.account(20, result(imported=10, duplicate=4, rejected=[1], skipped=[2, 3]))
        self.assertEqual(str(cm.exception), "rows read 20 but compared 15 + skipped 2 = 17: 3 row(s) not accounted for")

    def test_7_2_more_rows_accounted_than_read_is_refused_too(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.account(5, result(imported=4, skipped=[2, 3]))
        self.assertEqual(str(cm.exception), "rows read 5 but compared 4 + skipped 2 = 6: -1 row(s) not accounted for")

    def test_7_2_rejected_rows_are_counted_once_inside_compared(self):
        got = self.tool.account(3, result(rejected=[7, 8, 9]))
        self.assertEqual((got["compared"], got["rejected"], got["skipped"]), (3, 3, 0))

    def test_7_2_a_row_listed_as_both_skipped_and_rejected_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            self.tool.account(3, result(imported=1, rejected=[8], skipped=[8]))
        self.assertEqual(str(cm.exception), "row(s) both rejected and skipped: [8]")


if __name__ == "__main__":
    unittest.main()
