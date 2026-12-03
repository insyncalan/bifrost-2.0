"""G11 row 2089 (follow-up of row 2068 part 2): this file holds ONLY the tools/build_results.py case (ticket AP9 site, line 265); the other sites of the row are covered by PR 893.
main() tells a count note ("5 events skipped") from an error text by its first character being a digit. That check must take 0-9 only: a full-width five (U+FF15) is not a digit here.
The events reader is faked, a temp bodies file is the only file read, no clock, no KV."""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_results  # noqa: E402
import sweep_tick  # noqa: E402

FULL5 = "５"
ARABIC5 = "٥"


def run_main(note):
    lines = []
    with tempfile.TemporaryDirectory() as d:
        bodies = os.path.join(d, "bodies.json")
        with open(bodies, "w") as f:
            f.write("{}")
        with mock.patch.object(sweep_tick, "events_from_file", return_value=({}, [note])):
            rc = build_results.main(["--events", os.path.join(d, "e.json"), "--bodies", bodies], reader=lambda: ({}, []), clock=lambda: 0, out=lines.append)
    return rc, lines


class Sites(unittest.TestCase):
    def test_build_results_events_note_check_takes_ascii_digits_only(self):
        rc, lines = run_main("5 events skipped")
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: events file: 5 events skipped") for x in lines), lines)
        self.assertFalse(any("an input file was not read" in x for x in lines), lines)
        for digit in (FULL5, ARABIC5):
            rc, lines = run_main(digit + " events skipped")
            self.assertEqual(rc, 2)
            self.assertTrue(any("an input file was not read" in x for x in lines), (digit, lines))
            self.assertFalse(any(x.startswith("NOT CHECKED: events file:") for x in lines), (digit, lines))


if __name__ == "__main__":
    unittest.main()
