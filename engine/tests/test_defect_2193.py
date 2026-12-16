"""Row 2193 (Bifrost defect): shadow_daily reports an empty ledger or a truncated day as CLEAN, copy files inflate the 7-day streak, a non-dict KV row and a forged stdout line pass, the temp name has no pid;
event_writers_tick reads a lost events stream as nothing due and counts an append that returned False. Fixtures and tmp dirs only: no network, no real day file, no real event."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import event_writers_tick as ewt  # noqa: E402
import shadow_daily  # noqa: E402
from bifrost import db, ledger  # noqa: E402
from test_g11_event_writers_kv import Store, ROWS, NOW, HOURS, T_QA, ev  # noqa: E402

PLAN = "insyncalan/clark-plan"
DAY = "2026-11-28"
EMPTY_KEEPER = {"tickets": {}, "events": [], "writes": []}


def item(n, status, release=None):
    return {"status": status, "release": release, "type": "Issue", "content": {"number": n, "repository": PLAN}}


class Tick(unittest.TestCase):
    def run_main(self, store, rows):
        out = []
        rc = ewt.main(["--kv"], out=out.append, now=NOW, hours=HOURS, source=lambda: (rows, [], store))
        return rc, out

    def test_a_lost_event_stream_is_not_checked(self):
        rc, out = self.run_main(Store([]), {T_QA: ROWS[T_QA]})      # purged stream, a row at QA
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") and T_QA in x for x in out), out)
        rc, out = self.run_main(Store([]), {})      # no row, nothing could be due: unchanged
        self.assertEqual((rc, out), (0, ["event_writers_tick live=0 round_limit=0 qa_timeout=0 not_written=0"]))
        # item 10: a row at QA whose own ticket has no move-in event while the stream holds another ticket's events
        rc, out = self.run_main(Store([ev("999", None, 1, 900, 1), ev("999", 1, 2, 1000, 2)]), {T_QA: ROWS[T_QA]})
        self.assertEqual(rc, 2, out)
        self.assertTrue(any(x.startswith("NOT CHECKED") and T_QA in x for x in out), out)
        # an append that returns False is not counted and is said
        events = [ev(T_QA, None, 1, 900, 1), ev(T_QA, 1, 2, 1000, 2), ev(T_QA, 2, 3, 2000, 3)]
        store = Store(events)
        store.append = lambda subject, payload, msg_id: False
        out, sw = [], os.path.join(tempfile.mkdtemp(), "live")
        open(sw, "w").close()
        rc = ewt.main(["--kv", "--apply", "--live-file", sw], out=out.append, now=NOW, hours=HOURS, source=lambda: ({T_QA: ROWS[T_QA]}, [], store))
        self.assertEqual(rc, 2, out)
        self.assertNotIn("wrote QA_TIMEOUT " + T_QA, out)
        self.assertIn("event_writers_tick live=1 round_limit=0 qa_timeout=0 not_written=1", out)
        self.assertTrue(any(x.startswith("NOT CHECKED: " + T_QA) for x in out), out)


if __name__ == "__main__":
    unittest.main()
