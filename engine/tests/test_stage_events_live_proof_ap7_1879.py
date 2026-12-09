"""Row 1879 AP7: the live proof counts only the lines the import selects (paired and later lines are not missing)."""
import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import stage_events_live_proof as lp  # noqa: E402
from bifrost import stage_events as se  # noqa: E402
from bifrost import stage_events_import as imp  # noqa: E402

SWAP = 1_800_000_000


def line(t, row, to=3):
    return {"t": t, "row": row, "from": to - 1, "to": to}


def guard_event(row, to, ts):
    return {"ticket": str(row), "from": to - 1, "to": to, "ts": ts, "actor": "g", "role": None, "basis": "guard", "pr": None, "source_rev": 7}


class Stream:
    """An async store with message-id dedup; read_all() is sync like the live reader."""
    def __init__(self):
        self.msgs, self.ids = [], set()

    async def append(self, subject, payload, msg_id):
        if msg_id in self.ids:
            return False
        self.ids.add(msg_id)
        self.msgs.append((subject, payload))
        return True

    def read_all(self):
        return list(self.msgs)


class Ap7(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.before = line(SWAP - 500, 1)
        self.unpaired = line(SWAP + 100, 2)
        self.paired = line(SWAP + 200, 3)
        self.later = line(SWAP + 5000, 4)
        self.lines = [self.before, self.unpaired, self.paired, self.later]
        self.guard = [guard_event(3, 3, SWAP + 210)]

    def imported_log(self, lines=None):
        """the log after the import tool ran on the lines: the guard events plus the imported ones"""
        chosen, _ = imp.select(lines or self.lines, SWAP, self.guard)
        return list(self.guard) + [se.import_event(ln) for ln in chosen]

    def run_it(self, events, swap, lines=None):
        p = os.path.join(self.d, "mv.jsonl")
        with open(p, "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in (lines or self.lines)) + "\n")
        a = types.SimpleNamespace(movements=p, mode_file=None, movements_old=None, swap=swap)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = lp.run(a, events, None, {})
        return rc, out.getvalue()

    def test_ap7_ignores_paired_and_later_lines(self):
        st, msg = lp.ap7(self.imported_log(), self.lines, SWAP)
        self.assertEqual(st, "OK", msg)
        self.assertIn("missing=0", msg)
        self.assertIn("paired=1", msg)
        self.assertIn("later=1", msg)

    def test_ap7_through_run_with_swap(self):
        rc, out = self.run_it(self.imported_log(), str(SWAP))
        self.assertIn("AP7 OK", out)
        self.assertIn("missing=0", out)

    def test_a_chosen_line_absent_from_the_log_stays_fail_with_its_count(self):
        log = [e for e in self.imported_log() if e["ticket"] != "2"]    # the unpaired line is not in the log
        st, msg = lp.ap7(log, self.lines, SWAP)
        self.assertEqual(st, "FAIL")
        self.assertIn("missing=1", msg)
        self.assertIn("adds 1", msg)

    def test_a_missing_or_non_numeric_swap_is_not_checked_rc_2_and_nothing_is_read(self):
        for bad in (None, "", "abc", "12x", "-5"):
            rc, out = self.run_it(self.imported_log(), bad)
            self.assertEqual(rc, 2, (bad, out))
            self.assertIn("ap7=NOT CHECKED", out)
        a = types.SimpleNamespace(movements=os.path.join(self.d, "nope"), mode_file=None, movements_old=None, swap="abc")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            lp.run(a, self.imported_log(), None, {})
        self.assertIn("swap", out.getvalue())
        self.assertNotIn("nope", out.getvalue())                          # the file was not opened

    def test_the_second_import_still_adds_0(self):
        store = Stream()
        asyncio.run(se.arecord(store, self.guard[0]))
        rc, rep = asyncio.run(imp.run(store, store, self.lines, SWAP, apply=True))
        self.assertEqual(rc, 0, rep)
        self.assertEqual((rep["written"], rep["second_written"]), (2, 0))
        events, why = se.read_events(store)
        st, msg = lp.ap7(events, self.lines, SWAP)
        self.assertEqual(st, "OK", msg)
        self.assertIn("missing=0", msg)
        self.assertIn("adds 0", msg)


if __name__ == "__main__":
    unittest.main()
