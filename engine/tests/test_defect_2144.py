"""Row 2144: tools/sweep_comments.py makes STATE/issue-comments.json ({ticket: [comment bodies, oldest first]}), the file tools/sweep_tick.py --comments reads for the done-check rung.
Everything is injected: a stub KV opener, a fake Dum-E document reader, a temp folder. No live KV, no Dum-E, no GitHub, no crontab. No test is skipped."""
import importlib
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_ledger  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "sweep_comments.py")
MAX_BYTES = 8 * 1024 * 1024


def tool():
    return importlib.import_module("sweep_comments")


class KV:
    """A stand-in for the opened KVLedger (read only)."""
    def __init__(self, rows, boom=None):
        self.r, self.boom, self.closed = rows, boom, 0

    def rows(self):
        if self.boom is not None:
            raise self.boom
        return self.r

    def failed_lines(self):
        return []

    def close(self):
        self.closed += 1


def row(stage):
    return {"stage": stage, "stage_numbering": 2, "sub_state": None, "pr": 5}


class Dume:
    """The fake Dum-E document reader: doc(ticket) -> the stored issue document or None; it records every call."""
    def __init__(self, docs, boom=()):
        self.docs, self.boom, self.calls = docs, set(boom), []

    def __call__(self, t):
        self.calls.append(t)
        if t in self.boom:
            raise OSError("store down")
        return self.docs.get(t)


def doc(*bodies):
    return {"body": "ticket text", "comments": [{"body": b, "id": i, "user": "insyncalan", "created_at": "2026-12-06T10:%02d:00Z" % i} for i, b in enumerate(bodies)]}


def run(rows, reader, out_path, *extra, boom=None):
    lines = []
    rc = tool().main(["--out", out_path] + list(extra), out=lines.append, opener=lambda n: KV(rows, boom), reader=reader)
    return rc, lines


def slurp(p):
    with open(p) as f:
        return f.read()


class Defect2144(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "issue-comments.json")

    def test_tool_writes_the_comments_per_ticket(self):
        """AP1"""
        rd = Dume({"11": doc("first", "APPROVE-DONECHECK 11 abc"), "12": doc()})
        rc, lines = run({"11": row(5), "12": row(2)}, rd, self.out, "--write")
        self.assertEqual(rc, 0, lines)
        self.assertEqual(json.loads(slurp(self.out)), {"version": 2, "comments": {"11": [{"author": "insyncalan", "created_at": "2026-12-06T10:00:00Z", "body": "first"}, {"author": "insyncalan", "created_at": "2026-12-06T10:01:00Z", "body": "APPROVE-DONECHECK 11 abc"}], "12": []}})
        self.assertTrue(stat.S_ISREG(os.lstat(self.out).st_mode))
        self.assertEqual(stat.S_IMODE(os.lstat(self.out).st_mode), 0o600)
        self.assertIn("sweep_comments tickets=2 entries=2 not_checked=0 written=%s" % self.out, lines[-1])

    def test_comments_are_sorted_oldest_first(self):
        """Head ruling: the stored order is not trusted; stable for equal times; no created_at is NOT CHECKED"""
        cs = [{"body": "c", "created_at": "2026-12-06T12:00:00Z"}, {"body": "a", "created_at": "2026-12-06T10:00:00Z"},
              {"body": "b1", "created_at": "2026-12-06T14:00:00+04:00"}, {"body": "b2", "created_at": "2026-12-06T10:00:00Z"}]
        bad = {"comments": [{"body": "x", "created_at": "2026-12-06T10:00:00Z"}, {"body": "y"}]}
        rd = Dume({"11": {"comments": cs}, "12": bad})
        rc, lines = run({"11": row(5), "12": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(slurp(self.out)), {"version": 2, "comments": {"11": [{"author": None, "created_at": "2026-12-06T10:00:00Z", "body": b} for b in ("a", "b1", "b2")] + [{"author": None, "created_at": "2026-12-06T12:00:00Z", "body": "c"}]}})      # a, b1 (14:00+04:00) and b2 are all 10:00Z: stored order kept
        self.assertEqual(len([x for x in lines if "ticket 12:" in x]), 1)

    def test_unreadable_ticket_is_absent_and_not_checked(self):
        """AP2"""
        rd = Dume({"11": doc("a"), "13": doc("b", 7)}, boom=["12"])      # 12 raises, 13 has a comment that is no text, 14 has no stored copy
        rc, lines = run({"11": row(5), "12": row(5), "13": row(5), "14": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(slurp(self.out)), {"version": 2, "comments": {"11": [{"author": "insyncalan", "created_at": "2026-12-06T10:00:00Z", "body": "a"}]}})
        nc = [x for x in lines if x.startswith("NOT CHECKED: ticket")]
        self.assertEqual(len(nc), 3, lines)
        for t in ("12", "13", "14"):
            self.assertEqual(len([x for x in nc if "ticket %s:" % t in x]), 1, lines)
        self.assertIn("not_checked=3", lines[-1])

    def test_tool_reads_only_through_dume(self):
        """AP3"""
        rd = Dume({"11": doc("a")})
        boom = AssertionError("no process may be started")
        with mock.patch("subprocess.run", side_effect=boom), mock.patch("subprocess.Popen", side_effect=boom), mock.patch("os.system", side_effect=boom):
            rc, lines = run({"11": row(5)}, rd, self.out, "--write")
        self.assertEqual((rc, rd.calls), (0, ["11"]))
        src = slurp(TOOL)
        for word in ("subprocess", "os.system", "urllib", "requests", "http.client", "socket"):
            self.assertNotIn(word, src)
        self.assertNotIn('"gh"', src)
        self.assertNotIn("'gh'", src)
        self.assertIsNone(re.search(r"\bgh\b", src))      # no gh command and no mention of one

    def test_a_failed_run_leaves_the_old_file(self):
        """AP4"""
        old = '{"99": ["old"]}\n'
        with open(self.out, "w") as f:
            f.write(old)
        # the KV cannot be read, the opener raises, nothing could be read from Dum-E, a bad write: the old file stays byte for byte
        cases = [
            dict(rows={"11": row(5)}, rd=Dume({"11": doc("a")}), boom=OSError("kv down")),
            dict(rows={"11": row(5)}, rd=Dume({}, boom=["11"])),
            dict(rows={"11": row(5)}, rd=Dume({})),
        ]
        for c in cases:
            rc, lines = run(c["rows"], c["rd"], self.out, "--write", boom=c.get("boom"))
            self.assertEqual(rc, 2, lines)
            self.assertEqual(slurp(self.out), old, lines)
        lines = []
        rc = tool().main(["--out", self.out, "--write"], out=lines.append, opener=lambda n: (_ for _ in ()).throw(RuntimeError("no kv")), reader=Dume({}))
        self.assertEqual((rc, slurp(self.out)), (2, old))
        with mock.patch("os.replace", side_effect=OSError("disk")):
            rc, lines = run({"11": row(5)}, Dume({"11": doc("a")}), self.out, "--write")
        self.assertEqual((rc, slurp(self.out)), (2, old))
        self.assertEqual([n for n in os.listdir(self.tmp.name)], ["issue-comments.json"])      # no temp file is left
        rc, lines = run({"11": row(5)}, Dume({"11": doc("a")}), self.out)      # dry: nothing written
        self.assertEqual(slurp(self.out), old)
        self.assertIn("written=-", lines[-1])

    def test_sweep_reads_the_written_file_for_a_stage_5_row(self):
        """AP5: the file the tool writes is what the sweep's done-check reader takes for a stage 5 row (the reader is row 2134's donecheck_data once it is on main; the file contract is checked either way)."""
        rd = Dume({"21": doc("note", "APPROVE-DONECHECK 21 deadbeef by Romanoff"), "22": doc("NOT-COMPLETE-DONECHECK 22 deadbeef by Romanoff")})
        rc, lines = run({"21": row(5), "22": row(5)}, rd, self.out, "--write")
        self.assertEqual(rc, 0, lines)
        st = os.lstat(self.out)
        self.assertTrue(stat.S_ISREG(st.st_mode) and st.st_size <= MAX_BYTES)
        got = json.loads(slurp(self.out))
        self.assertIsInstance(got, dict)
        self.assertEqual(got["version"], 2)
        for t, entries in got["comments"].items():
            self.assertIsInstance(t, str)
            self.assertIsInstance(entries, list)
            self.assertTrue(all(isinstance(e["body"], str) and isinstance(e["created_at"], str) and e["author"] == "insyncalan" for e in entries))
        from bifrost import sweep_readers
        reader = getattr(sweep_readers, "donecheck_data", None)
        if reader is not None:
            self.assertEqual(reader("21", got), {"verdict": "pass"})
            self.assertEqual(reader("22", got), {"verdict": "fail"})
        else:
            self.assertIn("APPROVE-DONECHECK 21", got["comments"]["21"][1]["body"])      # row 2134 is not on this base: the reader is not there yet


if __name__ == "__main__":
    unittest.main()
