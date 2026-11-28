"""P6-07 gaps: CI result lines from the collector carry run id and finish time, and the newest run per head and check name wins (a late older line is
flagged stale and never replaces the newer one). Pinned with the real Collector on own check_run payloads (no GitHub, no clock, no sleep)."""
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
H1 = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
H2 = "b2c3d4e5f60718293a4b5c6d7e8f9012345678a1"


def line(run, head=H1, at="2026-11-27T10:00:00Z", conclusion="success", name="Tests passed", pr=1712, status="completed"):
    return {"event": "check_run", "payload": {"check_run": {
        "id": run, "name": name, "head_sha": head, "status": status, "conclusion": conclusion, "completed_at": at,
        "html_url": "https://example.invalid/run/%s" % run, "pull_requests": [{"number": pr}], "check_suite": {"head_branch": "row-%s" % pr}, "app": {"slug": "github-actions"}},
        "sender": {"login": "ci"}}}


def play(*items):
    from bifrost.collector import Collector
    out = []
    c = Collector(out.append)
    for it in items:
        c.ingest(it)
    return out, c


def kept(c, head, name="Tests passed"):
    got = c.current_checks(head).get(name)
    return None if got is None else (got["run_id"], got["result"])


class NewestPerHead(unittest.TestCase):
    def test_the_result_line_carries_run_id_and_finish_time(self):
        out, _ = play(line(5, at="2026-11-27T10:00:00Z"))
        e = out[0]
        self.assertEqual((e["name"], e["run_id"], e["check"], e["finished_utc"], e["stale"], e["result"]), ("CI_RESULT", 5, "Tests passed", "2026-11-27T10:00:00Z", False, "pass"))
        self.assertTrue(e["finished_at"].endswith("+04:00"), e["finished_at"])

    def test_two_lines_one_head_the_later_finish_wins_in_either_arrival_order(self):
        old, new = line(5, at="2026-11-27T10:00:00Z", conclusion="failure"), line(6, at="2026-11-27T10:05:00Z")
        for order in ((old, new), (new, old)):
            out, c = play(*order)
            self.assertEqual(kept(c, H1), (6, "pass"), order)
            self.assertEqual({e["run_id"]: e["stale"] for e in out}, {5: order[0] is new, 6: False})

    def test_finish_time_beats_run_id_and_run_id_breaks_an_equal_finish_time(self):
        _, c = play(line(9, at="2026-11-27T10:00:00Z", conclusion="failure"), line(7, at="2026-11-27T10:05:00Z"))
        self.assertEqual(kept(c, H1), (7, "pass"))                       # a lower run id that finished later is the newest
        out, c = play(line(8, at="2026-11-27T10:00:00Z"), line(7, at="2026-11-27T10:00:00Z", conclusion="failure"))
        self.assertEqual((kept(c, H1), out[1]["stale"]), ((8, "pass"), True))
        out, c = play(line(7, at="2026-11-27T10:00:00Z", conclusion="failure"), line(8, at="2026-11-27T10:00:00Z"))
        self.assertEqual((kept(c, H1), out[1]["stale"]), ((8, "pass"), False))

    def test_the_other_head_and_the_other_check_name_are_untouched(self):
        _, c = play(line(5, head=H2, at="2026-11-27T09:00:00Z"), line(6, name="lint", at="2026-11-27T09:00:00Z"),
                    line(8, at="2026-11-27T10:05:00Z"), line(7, at="2026-11-27T10:00:00Z", conclusion="failure"))
        self.assertEqual((kept(c, H1), kept(c, H2), kept(c, H1, "lint")), ((8, "pass"), (5, "pass"), (6, "pass")))
        self.assertEqual(kept(c, H2, "lint"), None)

    def test_a_late_old_line_on_a_head_with_no_newer_one_is_the_line_that_counts(self):
        _, c = play(line(7, at="2026-11-27T10:00:00Z", conclusion="failure"))
        self.assertEqual(kept(c, H1), (7, "fail"))

    def test_empty_set_and_lines_that_are_not_completed_give_nothing(self):
        _, c = play()
        self.assertEqual((c.current_checks(H1), c.current_checks(None)), ({}, {}))
        out, c = play(line(5, status="in_progress"))
        self.assertEqual((out, c.current_checks(H1)), ([], {}))

    def test_a_line_for_another_ticket_is_kept_apart_by_head(self):
        out, c = play(line(5, pr=1712, at="2026-11-27T10:00:00Z"), line(6, head=H2, pr=1800, at="2026-11-27T09:00:00Z", conclusion="failure"))
        self.assertEqual([e["ticket"] for e in out], ["1712", "1800"])
        self.assertEqual((kept(c, H1), kept(c, H2), [e["stale"] for e in out]), ((5, "pass"), (6, "fail"), [False, False]))

    def test_a_cancelled_newer_run_never_replaces_and_the_returned_dict_is_a_copy(self):
        _, c = play(line(5, at="2026-11-27T10:00:00Z"), line(6, at="2026-11-27T10:10:00Z", conclusion="cancelled"))
        self.assertEqual(kept(c, H1), (5, "pass"))
        c.current_checks(H1).clear()
        self.assertEqual(kept(c, H1), (5, "pass"))

    def test_the_same_run_delivered_twice_is_one_line_and_not_stale(self):
        out, c = play(line(5), line(5))
        self.assertEqual(([e["stale"] for e in out], kept(c, H1)), ([False], (5, "pass")))


if __name__ == "__main__":
    unittest.main()
