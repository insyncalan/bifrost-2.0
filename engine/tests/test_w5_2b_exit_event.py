"""W5-2b: the exit check names the done signal's PR, head, actor and time, and the BUILD_EXIT_CHECKED event carries them (pass and fail). A missing actor or time is "not checked", never invented."""
import json
import unittest

from bifrost import db, exit_check as x, ledger

HEAD = "b" * 40
NAMED = ["tests/test_x.py::test_b"]


def facts(**more):
    sig = {"head": HEAD, "pr": 9, "ticket": "1712", "actor": "builder-login", "time": "28-11-2026 19:40"}
    f = {"ticket": "1712", "head": HEAD, "ready_for_qa": sig, "named_tests": NAMED, "tests_in_change": list(NAMED), "tests_changed": list(NAMED),
         "pre_ci": {"head": HEAD, "result": "pass"}, "scan": {"head": HEAD, "result": "clean"}}
    return dict(f, **more)


class Output(unittest.TestCase):
    def test_pass_and_fail_both_echo_the_done_signal(self):
        ok = x.exit_check(facts())
        self.assertEqual((ok["result"], ok["head"], ok["pr"], ok["actor"], ok["time"]), ("pass", HEAD, 9, "builder-login", "28-11-2026 19:40"))
        bad = x.exit_check(facts(scan={"head": HEAD, "result": "dirty"}))
        self.assertEqual((bad["result"], bad["head"], bad["pr"], bad["actor"], bad["time"]), ("fail", HEAD, 9, "builder-login", "28-11-2026 19:40"))

    def test_a_missing_actor_or_time_is_not_checked_and_never_invented(self):
        sig = {"head": HEAD, "pr": 9, "ticket": "1712"}
        got = x.exit_check(facts(ready_for_qa=sig))
        self.assertTrue(got["actor"].startswith(x.NC) and got["time"].startswith(x.NC))
        self.assertEqual((got["pr"], got["head"]), (9, HEAD))
        none = x.exit_check(facts(ready_for_qa=None, head=None))
        self.assertTrue(all(str(none[k]).startswith(x.NC) for k in ("head", "pr", "actor", "time")))
        self.assertEqual(none["result"], "fail")


class Event(unittest.TestCase):
    def test_the_event_body_carries_pr_head_actor_time_and_the_ledger_keeps_it(self):
        ev = x.build_event(x.exit_check(facts()))
        self.assertEqual(ev, {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": HEAD, "evidence": {"pr": 9, "actor": "builder-login", "time": "28-11-2026 19:40"}})
        con = db.migrate(db.connect())
        for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, ev), 1):
            out = ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": str(i), "event": e, "actor": "dume", "role": "Builder", "ts": i}, writer="Builder")
            self.assertEqual(out["status"], "accepted", out)
        row = con.execute("SELECT head, result, evidence, stage FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED'").fetchone()
        self.assertEqual((row["head"], row["result"], row["stage"]), (HEAD, "pass", 3))
        self.assertEqual(json.loads(row["evidence"]), ev["evidence"])

    def test_a_failing_exit_event_keeps_the_ticket_in_build_with_the_same_fields(self):
        ev = x.build_event(x.exit_check(facts(scan={"head": HEAD, "result": "dirty"})))
        self.assertEqual((ev["result"], ev["evidence"]["pr"]), ("fail", 9))
        con = db.migrate(db.connect())
        for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}, ev), 1):
            out = ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": str(i), "event": e, "actor": "dume", "role": "Builder", "ts": i}, writer="Builder")
            self.assertEqual(out["status"], "accepted", out)
        self.assertEqual(con.execute("SELECT stage FROM ticket_state WHERE ticket = 'T1'").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()
