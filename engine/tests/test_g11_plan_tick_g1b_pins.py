"""Row 2046 (G11): pins for tools/plan_tick.py that the g1 tests leave open.
(a) the exact line, run log entry and kept rank when the stop file appears between two row writes; a stop file present before the first row write.
(b) MAX_LIST: 1000 entries in depends_on / files_likely are accepted, 1001 is NOT CHECKED.
(c) the sha is taken from the bytes read (plan_sha directly, and the run log tag in a dry run).
Helpers are in test_g11_plan_tick.py (imported, not copied)."""
import hashlib
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, CLEAN, SUMMARY, hint, ledger, row, slurp, tool  # noqa: E402

ROWS3 = {"10": row(1, "P0"), "20": row(1, "P1"), "30": row(1, "P2")}


class StopFile(Base):
    def hooked(self, rows, trigger):
        k, g, b = ledger(rows)
        real = g.write

        async def write(bk, key, new, **kw):
            r = await real(bk, key, new, **kw)
            if trigger == key:
                open(self.stop_path(), "w").close()
            return r
        g.write = write
        return self.run_apply(rows, {t: hint() for t in rows}, kv=(k, g, b))

    def test_stop_between_two_writes_exact_line_run_log_and_kept_rank(self):
        code, out, g, b = self.hooked(ROWS3, "10")
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 20: not written (Stopped)")
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED")]), 1)      # the run ends: 30 is not tried
        self.assertTrue(out[-1].endswith("mode=apply rows=3 planned=3 written=1 not_checked=1"), out)
        self.assertEqual([c["key"] for c in g.calls], ["10"])
        self.assertEqual(g.calls[0]["new"]["rank"], 0)      # row 10 keeps its new rank: nothing undoes it
        e = self.log_entries()
        self.assertEqual((e[-1]["mode"], e[-1]["rc"]), ("apply", 2))
        self.assertEqual(e[-1]["summary"].split(" plan=")[0], out[-1])
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "1", "1"))
        self.assertEqual(e[-2]["summary"].split(" plan=")[0], out[-1].split(" mode=")[0] + " mode=apply started")

    def test_stop_file_present_before_the_first_row_write_writes_nothing(self):
        t = tool()
        real = t.append_log

        def append(path, entry):
            r = real(path, entry)
            if "apply started" in entry["summary"]:      # after the gates, before the first row write
                open(self.stop_path(), "w").close()
            return r
        with mock.patch.object(t, "append_log", append):
            code, out, g, b = self.run_apply(ROWS3, {x: hint() for x in ROWS3})
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 10: not written (Stopped)")
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED")]), 1)
        self.assertEqual((g.calls, b.updates), ([], []))
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "0", "1"))
        self.assertEqual((self.log_entries()[-1]["mode"], self.log_entries()[-1]["rc"]), ("apply", 2))


class MaxList(Base):
    ROWS = {"10": row(1, "P0"), "20": row(1, "P1")}

    def dry(self, h20):
        return self.run_tool(self.ROWS, {"10": hint(), "20": h20})

    def test_depends_on_1000_is_accepted_1001_is_not_checked(self):
        code, out, g, b = self.dry(hint(["10"] * 1000))
        self.assertEqual((code, SUMMARY.match(out[-1]).groups()), (0, ("dry", "2", "2", "0", "0")), out[-2:])
        code, out, g, b = self.dry(hint(["10"] * 1001))
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 20: depends_on is not a list of ticket numbers")
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "1", "0", "1"))

    def test_files_likely_1000_is_accepted_1001_is_not_checked(self):
        files = ["f%d.py" % i for i in range(1001)]
        code, out, g, b = self.dry(hint([], files[:1000]))
        self.assertEqual((code, SUMMARY.match(out[-1]).groups()), (0, ("dry", "2", "2", "0", "0")), out[-2:])
        code, out, g, b = self.dry(hint([], files))
        self.assertEqual(code, 2)
        self.assertEqual(out[0], "NOT CHECKED: ticket 20: files_likely is not a list of paths (text)")
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "1", "0", "1"))


class ShaFromTheBytes(Base):
    def test_plan_sha_is_the_sha256_of_what_read_plan_returns(self):
        self.put_plan({"10": hint()})
        with open(self.plan, "rb") as f:
            self.assertEqual(tool().plan_sha(self.plan), hashlib.sha256(f.read()).hexdigest())
        with mock.patch.object(tool(), "read_plan", lambda p: b"other bytes"):
            self.assertEqual(tool().plan_sha(self.plan), hashlib.sha256(b"other bytes").hexdigest())
        self.assertIsNone(tool().plan_sha(os.path.join(self.dir, "missing.json")))      # a refused read has no sha

    def test_run_log_tag_is_the_sha_of_the_bytes_read_not_of_the_file(self):
        self.put_plan({"10": hint()})
        data = json.dumps({"10": hint()}, indent=4).encode()      # same plan, other bytes
        self.assertNotEqual(data, slurp(self.plan))
        with mock.patch.object(tool(), "read_plan", lambda p: data):
            code, out, g, b = self.run_tool({"10": row(1)}, None)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.log_entries()[-1]["summary"].endswith(" plan=" + hashlib.sha256(data).hexdigest()))

    def test_run_log_tag_is_not_the_sha_of_the_file_as_it_is_after_the_read(self):
        self.put_plan({"10": hint()})
        first = slurp(self.plan)
        real = tool().read_plan

        def read(path):
            data = real(path)
            self.put_plan({"10": hint(), "99": hint()})      # the file changes after the bytes are in hand
            return data
        with mock.patch.object(tool(), "read_plan", read):
            code, out, g, b = self.run_tool({"10": row(1)}, None)
        self.assertEqual(code, 0, out)
        self.assertNotEqual(slurp(self.plan), first)
        self.assertTrue(self.log_entries()[-1]["summary"].endswith(" plan=" + hashlib.sha256(first).hexdigest()))


if __name__ == "__main__":
    unittest.main()
