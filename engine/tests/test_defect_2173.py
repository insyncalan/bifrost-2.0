"""Row 2173: pickup_queue / pickup_queue_run. Stub reader, tmp dirs, no live KV. No test is skipped."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pickup_queue  # noqa: E402

READY = {"stage": 1, "stage_numbering": 2}


def reader_of(rows, notes=()):
    return lambda: (rows, list(notes))


def unreadable():
    raise OSError("kv down")


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.target = os.path.join(self.dir, "queue.json")
        self.lines = []

    def run_main(self, argv, reader):
        return pickup_queue.main(argv, reader=reader, out=self.lines.append)

    def text(self):
        return "\n".join(self.lines)

    def put(self, data):
        with open(self.target, "w") as f:
            f.write(data)

    def get(self):
        with open(self.target) as f:
            return f.read()


class Defect2173(Base):
    def test_no_ready_row_replaces_the_queue_with_an_empty_list(self):
        for rows in ({}, {"7": {"stage": 2, "stage_numbering": 2}}):
            self.lines.clear()
            self.put('["7"]\n')
            rc = self.run_main(["--write", self.target], reader_of(rows))
            self.assertEqual(rc, 2, self.text())
            self.assertIn("NOT CHECKED: pickup_queue did not run (no ready row in the KV)", self.text())
            self.assertEqual(json.loads(self.get()), [])
            self.assertEqual(os.listdir(self.dir), ["queue.json"])      # atomic: no temp file left

    def test_an_invalid_p_is_worded_as_invalid(self):
        for i, bad in enumerate(("P10", "p0", ["P1"], 0)):
            self.lines.clear()
            rows = {"1": dict(READY, p=bad)}
            self.run_main([], reader_of(rows))
            mine = [x for x in self.lines if "ticket 1 " in x]
            self.assertEqual(len(mine), 1, (bad, self.lines))
            self.assertIn("has an invalid p (%s)" % (bad,), mine[0])
            self.assertNotIn("has no p", self.text())
        self.lines.clear()
        self.run_main([], reader_of({"1": dict(READY)}))      # a missing p keeps the old words
        self.assertIn("NOT CHECKED: ticket 1 has no p, sorted after P3", self.text())

    def test_stopped_at_must_be_an_int(self):
        for bad in ("5", " 7 ", 5.5, str(10 ** 400), True, False, float("nan"), float("inf")):
            self.lines.clear()
            rows = {"1": dict(READY), "2": dict(READY, stopped={"at": bad, "reason": "r", "by": "x"})}
            self.run_main([], reader_of(rows))
            self.assertEqual(self.lines[0], '["1", "2"]', (bad, self.lines))      # not first
            self.assertEqual(len([x for x in self.lines if x.startswith("NOT CHECKED: ticket 2 ") and "stopped" in x]), 1, (bad, self.lines))
        self.lines.clear()
        rows = {"1": dict(READY), "2": dict(READY, stopped={"at": 5, "reason": "r", "by": "x"})}
        self.run_main([], reader_of(rows))
        self.assertEqual(self.lines[0], '["2", "1"]')      # a real int stop is still first
        self.assertEqual([x for x in self.lines if "stopped" in x], [])

    def test_write_and_plan_write_cannot_be_the_same_path(self):
        self.put('["9"]\n')
        rc = self.run_main(["--write", self.target, "--plan-write", self.target], reader_of({"1": dict(READY)}))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED", self.text())
        self.assertEqual(self.get(), '["9"]\n')

    def test_an_unreadable_kv_keeps_the_old_file(self):
        self.put('["7"]\n')
        rc = self.run_main(["--write", self.target], unreadable)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", self.text())
        self.assertEqual(self.get(), '["7"]\n')


if __name__ == "__main__":
    unittest.main()
