"""Plan item 3.7 'Each alert is one event and one report line, never silent' (the PM's pre-read 26-11 12:44, owed): EVERY sweep event kind of core.mjs SCHEDULER_EVENTS (the list is read
from core.mjs when the test runs) plus one kind the code does not know, each stored as a Scheduler event on a real store, then read through scheduler.report_lines:
exactly one non-empty line per event, the line count is the event count, and the CHASE line is exact.
Pins behaviour that is there already (scheduler.line and its fallback); it kills: line()'s fallback returning '' (an unknown kind goes silent) and the CHASE entry deleted."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db, readapi, scheduler  # noqa: E402

CORE = Path(__file__).resolve().parent.parent / "xstate" / "core.mjs"
UNKNOWN = "NO_SUCH_SWEEP_KIND"
TS = 1_700_000_000


def core_scheduler_events():
    m = re.search(r"export const SCHEDULER_EVENTS = \[([^\]]*)\]", CORE.read_text())
    return re.findall(r'"([A-Z_]+)"', m.group(1))


class EverySweepKindOneLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kinds = core_scheduler_events() + [UNKNOWN]
        cls.con = db.migrate(db.connect())
        cls.seqs = {}
        for n, k in enumerate(cls.kinds):
            ev = {"kind": k, "hours": 5, "stage": 2, "rows": [f"K{n}"], "resumed_by": ["Head"], "window_h": 24, "cut": "c1", "day": 8}
            cls.seqs[k] = db.append_event(cls.con, f"K{n}", ev, "Scheduler", f"sweep-{n}", TS + n)
        cls.lines = scheduler.report_lines(cls.con)

    def test_the_list_is_read_from_core_and_holds_chase(self):
        self.assertIn("CHASE", self.kinds)
        self.assertGreaterEqual(len(self.kinds), 2)
        self.assertEqual(len(set(self.kinds)), len(self.kinds), self.kinds)

    def test_line_count_is_event_count(self):
        n = self.con.execute("SELECT count(*) FROM events WHERE signed_by='Scheduler'").fetchone()[0]
        self.assertEqual(n, len(self.kinds))
        self.assertEqual(len(self.lines), n, self.lines)

    def test_exactly_one_non_empty_line_per_event_at_its_seq(self):
        for n, k in enumerate(self.kinds):
            got = [x for s, t, x in self.lines if s == self.seqs[k]]
            self.assertEqual(len(got), 1, (k, got))
            self.assertTrue(got[0].strip(), (k, got))
            self.assertTrue(got[0].startswith(f"ticket K{n}:"), (k, got[0]))
        self.assertEqual([s for s, _, _ in self.lines], sorted(self.seqs.values()))

    def test_an_unknown_kind_is_not_silent(self):
        (x,) = [x for s, _, x in self.lines if s == self.seqs[UNKNOWN]]
        self.assertIn(UNKNOWN, x)

    def test_the_chase_text_is_exact(self):
        n = self.kinds.index("CHASE")
        (x,) = [x for s, _, x in self.lines if s == self.seqs["CHASE"]]
        self.assertEqual(x, f"ticket K{n}: chase, no build output for 5 h")

    def test_api_report_carries_the_same_lines(self):
        st, body = readapi.route(self.con, "/api/report")
        self.assertEqual(st, 200)
        self.assertEqual([(x["seq"], x["ticket"], x["text"]) for x in body["lines"]], self.lines)


if __name__ == "__main__":
    unittest.main()
