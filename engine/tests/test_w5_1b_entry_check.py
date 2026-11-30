"""W5-1b: the entry check (Ready for Build -> Build) decides on gathered facts and its BUILD_ENTRY_CHECKED event carries PR, head, actor and time like the exit check's. One test per check, each with its refusal."""
import json
import os
import tempfile
import unittest

from bifrost import db, entry_check as e, exit_check, ledger

HEAD = "a" * 40


def facts(**more):
    f = {"ticket": "1712", "head": HEAD, "pickup": {"by": "Alan", "actor": "alan", "time": "28-11-2026 22:50", "pr": None}, "queue_top": "1712",
         "depends_on": [{"ticket": "1700", "merged": True}], "files": ["engine/bifrost/a.py"], "busy": [{"ticket": "1650", "stage": 2, "files": ["engine/bifrost/b.py"]}],
         "claim": {"owners": ["cap"]}, "five_hash": {"now": "h1", "ready": "h1"},
         "lint": {"pass": True, "codes": []}, "stamp": "current", "tests": ["test_a"], "already_on_main": []}
    return dict(f, **more)


def why(got, check):
    return [x["why"] for x in got["failing"] if x["check"] == check]


class Checks(unittest.TestCase):
    def test_all_facts_in_order_pass_with_no_reason(self):
        got = e.entry_check(facts())
        self.assertEqual((got["result"], got["reason"], got["failing"]), ("pass", None, []))

    def test_pickup_from_alan_or_a_jarvis_relay_that_quotes_him_only(self):
        self.assertEqual(e.entry_check(facts(pickup={"by": "Jarvis", "quote": "go", "actor": "j", "time": "t"}))["result"], "pass")
        self.assertTrue(why(e.entry_check(facts(pickup={"by": "Jarvis", "actor": "j", "time": "t"})), "pickup"))
        self.assertTrue(why(e.entry_check(facts(pickup={"by": "Cap", "actor": "c", "time": "t"})), "pickup"))
        self.assertTrue(why(e.entry_check(facts(pickup=None)), "pickup")[0].startswith(e.NC))

    def test_only_the_top_of_the_queue_is_picked(self):
        self.assertTrue(why(e.entry_check(facts(queue_top="1600")), "queue_order"))
        self.assertTrue(why(e.entry_check(facts(queue_top=None)), "queue_order")[0].startswith(e.NC))

    def test_every_dependency_must_have_merged(self):
        got = e.entry_check(facts(depends_on=[{"ticket": "1700", "merged": True}, {"ticket": "1701", "merged": False}, {"ticket": "1702"}]))
        self.assertEqual((got["result"], why(got, "dependencies"), got["reason"]), ("fail", ["not merged: 1701, 1702"], "blocked"))
        self.assertTrue(why(e.entry_check(facts(depends_on=None)), "dependencies")[0].startswith(e.NC))

    def test_a_shared_file_with_a_ticket_in_stages_2_to_4_is_a_clash(self):
        got = e.entry_check(facts(busy=[{"ticket": "1650", "stage": 3, "files": ["engine/bifrost/a.py"]}]))
        self.assertEqual((got["result"], got["reason"], why(got, "file_clash")), ("fail", "clash", ["same files as: 1650 (engine/bifrost/a.py)"]))
        self.assertEqual(e.entry_check(facts(busy=[{"ticket": "1712", "files": ["engine/bifrost/a.py"]}]))["result"], "pass")      # the ticket itself is no clash
        self.assertTrue(why(e.entry_check(facts(busy=None)), "file_clash")[0].startswith(e.NC))

    def test_a_clash_wins_over_blocked_when_both_fail(self):
        got = e.entry_check(facts(queue_top="1", busy=[{"ticket": "1650", "files": ["engine/bifrost/a.py"]}]))
        self.assertEqual(got["reason"], "clash")

    def test_the_claim_names_exactly_one_owner(self):
        self.assertTrue(why(e.entry_check(facts(claim={"owners": []})), "claim"))
        self.assertTrue(why(e.entry_check(facts(claim={"owners": ["cap", "banner"]})), "claim"))
        self.assertTrue(why(e.entry_check(facts(claim=None)), "claim")[0].startswith(e.NC))

    def test_a_changed_five_item_section_is_refused(self):
        self.assertTrue(why(e.entry_check(facts(five_hash={"now": "h2", "ready": "h1"})), "hash_matches"))
        self.assertTrue(why(e.entry_check(facts(five_hash={"now": None, "ready": "h1"})), "hash_matches")[0].startswith(e.NC))

    def test_no_head_is_never_a_match(self):
        got = e.entry_check(facts(head=None))
        self.assertEqual(got["result"], "fail")
        self.assertTrue(got["head"].startswith(e.NC))


class Event(unittest.TestCase):
    def submit_all(self, ev):
        con = db.migrate(db.connect())
        for i, x in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, ev), 1):
            out = ledger.submit(con, {"ticket": "T1", "source": "gh", "source_id": str(i), "event": x, "actor": "dume", "role": "Engine", "ts": i})
            self.assertEqual(out["status"], "accepted", out)
        return con

    def test_the_event_carries_the_same_evidence_fields_as_the_exit_check(self):
        ev = e.build_event(e.entry_check(facts(pickup={"by": "Alan", "actor": "alan", "time": "t", "pr": 9})))
        self.assertEqual(ev, {"type": "BUILD_ENTRY_CHECKED", "result": "pass", "head": HEAD, "evidence": {"pr": 9, "actor": "alan", "time": "t"}, "skipped": []})
        exit_ev = exit_check.build_event({"result": "pass", "head": HEAD, "pr": 9, "actor": "alan", "time": "t"})
        self.assertEqual(sorted(ev["evidence"]), sorted(exit_ev["evidence"]))
        con = self.submit_all(ev)
        row = con.execute("SELECT head, evidence, stage FROM event_log WHERE kind = 'BUILD_ENTRY_CHECKED'").fetchone()
        self.assertEqual((row["head"], row["stage"], json.loads(row["evidence"])), (HEAD, 2, ev["evidence"]))

    def test_a_missing_actor_or_time_is_not_checked_and_a_pickup_without_a_pr_says_none_yet(self):
        got = e.entry_check(facts(pickup={"by": "Alan"}))
        self.assertTrue(got["actor"].startswith(e.NC) and got["time"].startswith(e.NC) and got["pr"].startswith(e.NC))
        self.assertEqual(e.entry_check(facts())["pr"], "none yet")

    def test_a_clash_keeps_the_ticket_in_ready_for_build_with_the_reason_logged(self):
        ev = e.build_event(e.entry_check(facts(busy=[{"ticket": "1650", "files": ["engine/bifrost/a.py"]}])))
        self.assertEqual((ev["result"], ev["reason"], ev["evidence"]["actor"]), ("fail", "clash", "alan"))
        con = self.submit_all(ev)
        self.assertEqual(con.execute("SELECT stage FROM ticket_state WHERE ticket = 'T1'").fetchone()[0], 1)

    def test_the_command_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f.json")
            for f, code in ((facts(), 0), (facts(queue_top="1"), 1)):
                with open(p, "w") as fh:
                    json.dump(f, fh)
                self.assertEqual(e.main([p]), code)
            self.assertEqual(e.main([os.path.join(d, "none.json")]), 2)
            for bad in (facts(claim={"owners": [["cap"]]}), facts(files=[["a.py"]])):
                with open(p, "w") as fh:
                    json.dump(bad, fh)
                self.assertEqual(e.main([p]), 2, bad)


if __name__ == "__main__":
    unittest.main()
