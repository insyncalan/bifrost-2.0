"""Go-live (Cap): tools/board_fields.py makes the --fields file of tools/board_read.py from one board fields file.
Fixtures only: a temp folder; the tool opens the one input file and writes at most the one output file."""
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import board_fields as bf  # noqa: E402
import board_read as br  # noqa: E402

NAMES = ["0 Backlog", "1 Ready for Build", "2 Build", "3 QA", "4 Read", "5 Merged"]


def status(**kw):
    f = {"name": "Status", "id": "PVTSSF_x", "dataType": "SINGLE_SELECT", "rest_field_id": 4242,
         "options": [{"name": n, "id": "%08x" % (i + 1)} for i, n in enumerate(NAMES)]}
    f.update(kw)
    return f


def doc(*fields):
    return {"project": 3, "owner": "o", "project_node_id": "PVT_x", "title": "t", "fields": list(fields) or [status()]}


GOOD = {"field_id": 4242, "options": {n: "%08x" % (i + 1) for i, n in enumerate(NAMES)}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name
        self.inp = os.path.join(self.d, "fields-in.json")
        self.out_p = os.path.join(self.d, "fields.json")

    def put(self, obj, raw=None):
        with open(self.inp, "w") as fh:
            fh.write(raw if raw is not None else json.dumps(obj))

    def run_tool(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = bf.main(["--in", self.inp] + list(argv))
        self.lines = buf.getvalue().splitlines()
        return rc

    def files(self):
        return sorted(os.listdir(self.d))


class Good(Base):
    def test_dry_prints_the_file_and_writes_nothing(self):
        self.put(doc(status(), {"name": "Title", "id": "PVTF_t", "dataType": "TITLE", "rest_field_id": 1}))
        self.assertEqual(self.run_tool("--out", self.out_p), 0)
        self.assertEqual(self.files(), ["fields-in.json"])
        self.assertTrue(self.lines[0].startswith("dry: would write "))
        self.assertEqual(json.loads(self.lines[0][len("dry: would write "):]), GOOD)
        self.assertEqual(self.lines[-1], "board-fields field_id=4242 options=6 written=- not_checked=0")

    def test_write_makes_a_0600_file_that_board_read_reads_back(self):
        self.put(doc())
        self.assertEqual(self.run_tool("--out", self.out_p, "--write"), 0)
        self.assertEqual(self.files(), ["fields-in.json", "fields.json"])
        self.assertEqual(stat.S_IMODE(os.stat(self.out_p).st_mode), 0o600)
        self.assertEqual(json.load(open(self.out_p)), GOOD)
        self.assertEqual(br.read_fields(self.out_p), (4242, GOOD["options"]))
        self.assertEqual(self.lines[-1], "board-fields field_id=4242 options=6 written=%s not_checked=0" % self.out_p)


class NotChecked(Base):
    def refuse(self, why, *argv):
        with open(self.out_p, "w") as fh:
            fh.write("OLD GOOD FILE")
        self.assertEqual(self.run_tool("--out", self.out_p, "--write", *argv), 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: board fields: ") and why in ln for ln in self.lines), self.lines)
        self.assertEqual(open(self.out_p).read(), "OLD GOOD FILE")      # a NOT CHECKED never replaces a good file
        self.assertEqual(self.files(), sorted(f for f in ("fields-in.json", "fields.json") if os.path.exists(os.path.join(self.d, f))))      # and leaves no temp file
        self.assertIn("written=- not_checked=1", self.lines[-1])

    def test_no_status_field_or_two_or_not_single_select(self):
        self.put(doc({"name": "Title", "id": "x", "dataType": "TITLE", "rest_field_id": 1}))
        self.refuse("0 single-select fields named Status")
        self.put(doc(status(), status(id="PVTSSF_y")))
        self.refuse("2 single-select fields named Status")
        self.put(doc(status(dataType="TEXT")))
        self.refuse("0 single-select fields named Status")

    def test_rest_field_id_must_be_a_positive_int(self):
        for bad in (True, 0, -3, "4242", 4242.0, None):
            self.put(doc(status(rest_field_id=bad)))
            self.refuse("rest_field_id is not a positive int")

    def test_options_must_be_text_unique_and_name_ready_for_build(self):
        ok = status()["options"]
        self.put(doc(status(options=[])))
        self.refuse("no options")
        self.put(doc(status(options=ok + [{"name": "9 X", "id": "a" * 65}])))
        self.refuse("not text")
        self.put(doc(status(options=ok + [{"name": "", "id": "abc"}])))
        self.refuse("not text")
        self.put(doc(status(options=ok + [{"name": "9 X", "id": 7}])))
        self.refuse("not text")
        self.put(doc(status(options=ok + [{"name": "2 Build", "id": "ffff"}])))
        self.refuse("option name twice: 2 Build")
        self.put(doc(status(options=[o for o in ok if o["name"] != "1 Ready for Build"])))
        self.refuse('no option named "1 Ready for Build"')

    def test_bad_input_files(self):
        self.refuse_raw = lambda raw, why: (self.put(None, raw=raw), self.refuse(why))
        self.refuse_raw("not json", "too big or not json")
        self.refuse_raw('{"fields": [NaN]}', "too big or not json")
        self.refuse_raw("[1, 2]", "no fields list")
        self.refuse_raw("[" * 5000 + "]" * 5000, "too big or not json")
        self.refuse_raw(" " * (br.MAX_FIELDS_BYTES + 10), "too big or not json")
        os.remove(self.inp)
        self.refuse("input file not readable")


class Refused(Base):
    def test_write_needs_out(self):
        self.put(doc())
        self.assertEqual(self.run_tool("--write"), 2)
        self.assertIn("REFUSED: --write needs --out FILE; nothing written", self.lines)
        self.assertEqual(self.files(), ["fields-in.json"])

    def test_a_target_that_is_not_a_regular_file_is_refused(self):
        self.put(doc())
        os.mkdir(self.out_p)
        self.assertEqual(self.run_tool("--out", self.out_p, "--write"), 2)
        self.assertTrue(any(ln.startswith("REFUSED: ") and "not a regular file" in ln for ln in self.lines), self.lines)
        os.rmdir(self.out_p)
        os.symlink(self.inp, self.out_p)
        before = open(self.inp).read()
        self.assertEqual(self.run_tool("--out", self.out_p, "--write"), 2)
        self.assertEqual(open(self.inp).read(), before)

    def test_the_tool_starts_no_process_and_calls_no_network(self):
        src = open(os.path.join(ROOT, "tools", "board_fields.py"), encoding="utf-8").read()
        code = src.split('"""', 2)[2]
        for bad in ("subprocess", "socket", "urllib", "requests", "dume", "os.system", "--apply", "gh "):
            self.assertNotIn(bad, code, bad)


if __name__ == "__main__":
    unittest.main()
