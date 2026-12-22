"""Row 2351: tools/build_results.py gets an off-by-default --refresh-bodies: it reads the stored body of each stage-2 row (the injected body_reader; live = the Dum-E store reader of tools/pickup_inputs.py) and merges it into the --bodies file, whole (temp file, then rename).
An unreadable body keeps its old entry, is NOT CHECKED, exit 2. Rows not at stage 2 are left as they are. Fakes only (the rig of row 3a): no live KV, no Dum-E."""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_v1_n3a_build_results import Base, BODY, GOOD, SINCE, junit_text, build_results, row  # noqa: E402

NEW = BODY + "extra line\n"
EV = {"event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}


class Reader:
    def __init__(self, bodies):
        self.bodies, self.calls = bodies, []

    def __call__(self, t):
        self.calls.append(t)
        return self.bodies.get(t)


class Refresh(Base):
    def setUp(self):
        super().setUp()
        self.events([dict(EV, ticket="10"), dict(EV, ticket="11")])

    def go(self, reader, extra=("--refresh-bodies", "--write"), rows=None):
        lines = []
        rows = {"10": row(), "11": row()} if rows is None else rows
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args()[:-1] + list(extra)
        rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: SINCE + 10, out=lines.append, body_reader=reader)
        return rc, lines

    def stored(self):
        with open(self.bodies_path) as f:
            return json.load(f)

    def test_a_refresh_writes_each_stage_2_body_into_the_file(self):      # AP1
        self.bodies({"10": "old text"})      # 11 is missing, 10 is out of date
        r = Reader({"10": NEW, "11": BODY})
        self.go(r)
        self.assertEqual(self.stored(), {"10": NEW, "11": BODY})
        self.assertEqual(sorted(r.calls), ["10", "11"], r.calls)      # one read per row

    def test_an_unreadable_body_keeps_its_old_entry_and_is_not_checked(self):      # AP2
        self.bodies({"10": BODY, "11": "old eleven"})
        r = Reader({"10": NEW})      # 11 cannot be read
        rc, lines = self.go(r)
        self.assertEqual(self.stored(), {"10": NEW, "11": "old eleven"})      # nothing dropped
        mine = [x for x in lines if x.startswith("NOT CHECKED: ticket 11: ") and "body" in x and "old entry" in x]
        self.assertEqual(len(mine), 1, lines)
        self.assertEqual(rc, 2, lines)

    def test_a_failed_write_leaves_the_old_file(self):      # AP3
        self.bodies({"10": "old text"})
        with open(self.bodies_path, "rb") as f:
            before = f.read()
        with mock.patch.object(build_results.os, "replace", side_effect=OSError("disk")):
            rc, lines = self.go(Reader({"10": NEW, "11": BODY}))
        with open(self.bodies_path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(rc, 2, lines)
        self.assertTrue(any(x.startswith("NOT CHECKED") and "bodies" in x for x in lines), lines)
        self.assertEqual([x for x in os.listdir(self.dir) if x.startswith(".bodies.json.")], [], "no temp file left")

    def test_rows_not_at_stage_2_are_left_as_they_are(self):      # AP4 (pin, passes before and after)
        self.bodies({"10": BODY, "99": "a row that left stage 2"})
        r = Reader({"10": BODY, "99": "must not be read"})
        self.go(r, rows={"10": row(), "99": {"stage": 1, "stage_numbering": 2, "entered": 1}})
        self.assertEqual(self.stored()["99"], "a row that left stage 2")
        self.assertNotIn("99", r.calls)

    def test_a_refreshed_body_that_names_a_test_gives_a_results_entry(self):      # AP5
        self.junit(junit_text(GOOD))
        self.bodies({})
        rc, lines = self.go(Reader({"10": BODY}), rows={"10": row()})
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(self.made()), ["10"])
        self.assertEqual([x for x in lines if x.startswith("NOT CHECKED")], [], lines)

    def test_without_write_one_would_write_line_and_nothing_is_written(self):      # Romanoff M69786: the bodies file changes ONLY with --write
        self.bodies({"10": "old text"})
        with open(self.bodies_path, "rb") as f:
            before = f.read()
        r = Reader({"10": NEW, "11": BODY})
        rc, lines = self.go(r, extra=("--refresh-bodies",))
        with open(self.bodies_path, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(len([x for x in lines if x.startswith("would write: bodies file")]), 1, lines)
        self.assertEqual(sorted(r.calls), ["10", "11"])      # the bodies are read
        self.assertFalse(os.path.exists(self.out_path) or os.path.exists(self.hist_path))

    def test_off_by_default_nothing_is_read_or_changed(self):      # pin: no flag = the old tool
        self.bodies({"10": "old text"})
        r = Reader({"10": NEW})
        self.go(r, extra=("--write",))
        self.assertEqual((self.stored(), r.calls), ({"10": "old text"}, []))


if __name__ == "__main__":
    unittest.main()


class RefreshStage3(Refresh):
    """WO-M74322: a row the merged_catchup route moved 1 -> 3 never was at stage 2; its body must reach bodies.json too (qa_facts_make: `no ticket body`)"""
    def test_a_stage_3_row_gets_its_body_and_stage_1_4_5_do_not(self):
        self.bodies({"90": "keep 90", "91": "keep 91", "92": "keep 92"})
        r = Reader({"10": BODY, "30": NEW, "90": "must not", "91": "must not", "92": "must not"})
        rows = {"10": row(), "30": dict(row(), stage=3), "90": dict(row(), stage=1), "91": dict(row(), stage=4), "92": dict(row(), stage=5)}
        self.go(r, rows=rows)
        st = self.stored()
        self.assertEqual((st["10"], st["30"]), (BODY, NEW))
        self.assertEqual((st["90"], st["91"], st["92"]), ("keep 90", "keep 91", "keep 92"))
        self.assertEqual(sorted(r.calls), ["10", "30"], r.calls)

    def test_an_unreadable_stage_3_body_keeps_the_old_entry_and_is_not_checked(self):
        self.bodies({"30": "old thirty"})
        rc, lines = self.go(Reader({"10": BODY}), rows={"10": row(), "30": dict(row(), stage=3)})
        self.assertEqual(self.stored()["30"], "old thirty")
        self.assertEqual(len([x for x in lines if x.startswith("NOT CHECKED: ticket 30: ") and "old entry" in x]), 1, lines)
        self.assertEqual(rc, 2, lines)

    def test_a_stage_3_row_alone_is_read_even_with_no_stage_2_row(self):
        self.bodies({})
        r = Reader({"30": BODY})
        self.go(r, rows={"30": dict(row(), stage=3)})
        self.assertEqual((self.stored(), r.calls), ({"30": BODY}, ["30"]))
