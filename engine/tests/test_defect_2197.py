"""Row 2197: merge_tick takes the ticket of a merged PR from the KV row whose pr field equals the PR number (row 2196 writes it), falls back to the event's own ticket (the title/branch path) only when no row points at the PR, and says NOT CHECKED when the two disagree. Fake KV bucket under the real KVLedger; nothing real is opened."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import col, krow  # noqa: E402
from bifrost import merge_event  # noqa: E402
import merge_tick  # noqa: E402
import merge_tick_run  # noqa: E402


def run(rows, events):
    """-> (rc, stdout, the fake KV). One merge_tick.main --kv call with an injected KV."""
    k = fk.kvl(rows)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "ev.json")
        with open(p, "w") as f:
            json.dump(events, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = merge_tick.main(["--kv", "--events", p], opener=lambda name: k)
    return rc, buf.getvalue(), k


class Linked(unittest.TestCase):
    def test_a_linked_merged_pr_is_found_without_a_title(self):
        rc, out, k = run({"5": krow(pr=11)}, [col(ticket=None, pr=11)])
        self.assertEqual(k.bucket.updates, ["5"], out)
        self.assertEqual(k.bucket.row("5")["stage"], 5)
        self.assertEqual(k.bucket.row("5")["gh_state"]["pr"], 11)
        self.assertIn("written=1", out)
        self.assertNotIn("NOT CHECKED", out)
        self.assertEqual(rc, 0)

    def test_title_and_kv_disagreement_is_not_checked(self):
        rc, out, k = run({"5": krow(pr=11), "6": krow(pr=12)}, [col(ticket="6", pr=11)])
        self.assertEqual(k.bucket.updates, [])
        self.assertIn("NOT CHECKED", out)
        line = [x for x in out.splitlines() if x.startswith("NOT CHECKED")][0]
        self.assertIn("5", line)
        self.assertIn("6", line)
        self.assertIn("11", line)
        self.assertEqual(rc, 2)

    def test_a_pr_with_no_row_is_not_checked_not_nothing_to_do(self):
        rc, out, k = run({"5": krow(pr=11)}, [col(ticket=None, pr=99)])
        self.assertEqual(k.bucket.updates, [])
        line = [x for x in out.splitlines() if x.startswith("NOT CHECKED")]
        self.assertEqual(len(line), 1, out)
        self.assertIn("PR 99", line[0])
        self.assertEqual(rc, 2)

    def test_hostile_pr_values_do_not_crash_or_move(self):
        for bad in ("", 0, None, "7 ", [7], 10 ** 400, True, False, -1, 7.0):
            with self.subTest(pr=bad):
                rows = {"5": krow(pr=bad)}
                for ev_pr in (7, 1):      # 7 for '7 ' / [7] / 7.0; 1 for True
                    rc, out, k = run(rows, [col(ticket=None, pr=ev_pr)])
                    self.assertEqual(k.bucket.updates, [], (bad, ev_pr, out))
                    self.assertEqual(rc, 2)
                    self.assertNotIn("Traceback", out)
        # hostile event pr: no crash, no move, even when a row holds the same hostile value
        for bad in ("", 0, None, "7 ", [7], 10 ** 400, True):
            with self.subTest(event_pr=bad):
                ev = col(ticket=None, pr=7)
                ev["pr"] = bad
                rc, out, k = run({"5": krow(pr=7 if bad == [7] else bad if isinstance(bad, (str, int, type(None))) else 7)}, [ev])
                self.assertEqual(k.bucket.updates, [], (bad, out))
                self.assertEqual(rc, 2)

    def test_the_title_fallback_still_works(self):
        rc, out, k = run({"5": krow(pr=11)}, [col(ticket="5", pr=11)])      # the row and the event agree: no line
        self.assertEqual(k.bucket.updates, ["5"])
        self.assertNotIn("NOT CHECKED", out)
        rows = {"5": krow(pr=None), "6": krow(pr=12)}      # no row points at PR 21: the event's own ticket goes on to the existing guarded path, which decides as today (this row has no pr: its refusal line, no write)
        rc, out, k = run(rows, [col(ticket="5", pr=21)])
        self.assertEqual(k.bucket.updates, [])
        self.assertIn("NOT CHECKED: ticket 5: the event was not written: NotChecked: ticket 5: the row has no pr", out)
        self.assertEqual(rc, 2)

    def test_two_rows_with_one_pr_are_not_checked(self):
        rc, out, k = run({"5": krow(pr=11), "6": krow(pr=11)}, [col(ticket=None, pr=11)])
        self.assertEqual(k.bucket.updates, [])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)

    def test_the_run_drops_a_merge_found_by_its_pr_field_and_keeps_a_blocked_one(self):
        k = fk.kvl({"5": krow(pr=11), "6": krow(pr=12)})
        found, clash = col(ticket=None, pr=11), col(ticket="5", pr=12, sha="b" * 40)
        pending = [found, clash]
        merge_tick.merge_event.kv_merge_tick(k, merge_tick.resolve_tickets(pending, k.rows())[0][:1])
        probe = {"done": merge_event.kv_done(k.rows()), "merged": merge_tick_run.merged_tickets(k.rows()), "rows": k.rows()}
        self.assertEqual(merge_tick_run.prune_resolved(pending, probe), [clash])
        self.assertIsNone(merge_tick_run.prune_resolved(pending, {"done": None, "merged": (), "rows": None}))
        self.assertEqual(found["ticket"], None)      # the pending event itself is never rewritten


if __name__ == "__main__":
    unittest.main()
