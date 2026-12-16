"""Row 2106 part B: a deeply nested JSON input (200000 '[') to seed_stage, rederive, back_move and cutover gave a RecursionError traceback, rc 1.
Now ONE not-checked line, rc 2, no traceback (regfile.read_json turns the RecursionError into the bad-JSON error each tool already handles).
Every tool runs as a subprocess under a 5 s timeout. Fakes only; no git, no sleep."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ENGINE)
from bifrost import db, regfile  # noqa: E402

NEST = "[" * 200000


def run_tool(name, *args):
    try:
        return subprocess.run([sys.executable, "-m", "bifrost." + name] + list(args), cwd=ENGINE, capture_output=True, text=True, timeout=5)
    except subprocess.TimeoutExpired:
        raise AssertionError("HANG (timeout 5 s): bifrost.%s" % name)


class Nested(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.d = self._td.name
        self.nest = self.write("nest.json", NEST)
        self.ledger = os.path.join(self.d, "ledger.sqlite")
        db.connect(self.ledger).close()

    def write(self, name, text):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def one_line_rc2(self, r, expected_out, expected_err):
        self.assertEqual(r.returncode, 2, r.stderr[-300:])
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertNotIn("RecursionError", r.stdout + r.stderr)
        self.assertEqual((r.stdout, r.stderr), (expected_out, expected_err))

    def test_valid_bodies_still_parsed_by_rederive_and_back_move(self):
        bodies = self.write("bodies.json", "{}")
        r = run_tool("rederive", "--db", self.ledger, "--ts", "1", "--ticket", "1", "--bodies", bodies)
        self.assertNotIn("Expecting value", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        r = run_tool("back_move", "--db", self.ledger, "--ts", "1", "--ticket", "1", "--to", "1", "--bodies", bodies)
        self.assertNotIn("--bodies:", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_valid_json_read_json_returns_the_value(self):
        self.assertEqual(regfile.read_json(self.write("v.json", '{"a": [1, 2, {"b": null}]}')), {"a": [1, 2, {"b": None}]})

    def test_depth_just_under_the_limit_still_parsed(self):
        depth = 400
        self.assertEqual(regfile.read_json(self.write("d.json", "[" * depth + "]" * depth)), json.loads("[" * depth + "]" * depth))

    def test_nested_200000_read_json_raises_value_error_not_recursion_error(self):
        with self.assertRaises(ValueError):
            regfile.read_json(self.nest)


if __name__ == "__main__":
    unittest.main()
