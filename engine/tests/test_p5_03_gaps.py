"""P5-03 gap tests: the order to Dum-E to cut row-<id> from the latest main. The row's first tests (test_p5_build entry_all_six_pass..., test_p5_wire
entry_command_orders_the_branch) pin the kind, the branch name and the base on a pass, and that a refused check orders nothing. They leave open: the exact
envelope fields and ids, that the base is the main_sha given and nothing else, that a refusal carries reason and why and no owner, the entry command's exit 2
cases (message text, nothing queued), that no --queue writes nothing, that --now and not the file's clock stamps the order, and the next try."""
import contextlib
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_p5_build as pb
import test_p5_wire as pw

T0, BASE = pb.T0, pb.BASE


class Order(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def envs(self, ticket="1712", main_sha=BASE, ts=T0, **change):
        got = self.build.entry_check(pb.entry_facts(**change))
        return got, self.build.entry_envelopes(ticket, got, main_sha=main_sha, ts=ts)

    def test_the_order_envelope_is_exactly_the_branch_and_the_base(self):
        _, envs = self.envs()
        self.assertEqual(envs[1], {"ticket": "1712", "source": "build", "source_id": "1712:branch:%d" % T0, "ts": T0, "actor": "engine", "role": "Engine",
                                   "event": {"kind": "BRANCH_ORDERED", "branch": "row-1712", "base": BASE}})

    def test_the_order_carries_no_result_the_check_envelope_does(self):
        _, envs = self.envs()
        self.assertNotIn("result", envs[1])
        self.assertEqual((envs[0]["result"], envs[0]["source_id"]), ("pass", "1712:entry:%d" % T0))

    def test_the_base_is_the_main_sha_given_not_a_fact_of_the_ticket(self):
        other = "d" * 40
        _, envs = self.envs(main_sha=other)
        self.assertEqual(envs[1]["event"]["base"], other)
        self.assertNotIn(other, json.dumps(envs[0]))

    def test_the_branch_follows_the_ticket_number_given(self):
        _, envs = self.envs(ticket="30")
        self.assertEqual((envs[1]["event"]["branch"], envs[1]["ticket"], envs[1]["source_id"]), ("row-30", "30", "30:branch:%d" % T0))

    def test_the_order_comes_after_the_check_and_the_pass_names_the_owner(self):
        _, envs = self.envs(owners=[" Cap "])
        self.assertEqual([e["event"]["kind"] for e in envs], ["BUILD_ENTRY_CHECKED", "BRANCH_ORDERED"])
        self.assertEqual(envs[0]["event"], {"kind": "BUILD_ENTRY_CHECKED", "result": "pass", "failing": [], "owner": "Cap"})

    def test_a_refusal_has_one_envelope_with_reason_why_and_no_owner_and_no_order(self):
        got, envs = self.envs(owners=["Cap", "Banner"])
        self.assertEqual(len(envs), 1)
        self.assertEqual(envs[0]["event"], {"kind": "BUILD_ENTRY_CHECKED", "result": "fail", "reason": "blocked",
                                            "failing": [{"check": "one_owner", "why": "the claim names 2 owners, it must name one"}]})
        self.assertEqual(envs[0]["result"], "fail")
        self.assertNotIn("branch", json.dumps(envs))

    def test_a_pass_event_has_no_reason_key(self):
        _, envs = self.envs()
        self.assertNotIn("reason", envs[0]["event"])

    def test_two_failing_checks_give_the_stronger_reason_and_still_no_order(self):
        got, envs = self.envs(ready_since=T0 - 8 * pb.DAY, lint=False, in_flight=[{"ticket": "1650", "files": ["src/a.py"]}])
        self.assertEqual((got["reason"], [x["check"] for x in got["failing"]]), ("stale", ["file_clash", "freshness"]))
        self.assertEqual([e["event"]["kind"] for e in envs], ["BUILD_ENTRY_CHECKED"])


class Command(pw.Wired):
    def facts(self, **change):
        f = {"ticket": self.entry_facts()["ticket"], "queue": [{"id": "1712", "priority": "P1", "release": "1.4"}], "merged": ["1700"],
             "in_flight": [{"ticket": "1650", "files": ["src/b.py"]}], "main_changed": ["src/z.py"], "lint": None, "main_sha": self.base}
        f.update(change)
        return f

    def stderr_of(self, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = self.build.main([str(a) for a in args])
        return code, err.getvalue()

    def outbox_rows(self):
        con = sqlite3.connect(self.path)
        try:
            return con.execute("SELECT count(*) FROM outbox").fetchone()[0]
        finally:
            con.close()

    def test_a_pass_without_queue_prints_both_and_writes_nothing(self):
        code, printed = self.call(self.build.main, self.path, "entry", self.file("f.json", self.facts()), "--now", T0)
        self.assertEqual((code, [e["event"]["kind"] for e in printed]), (0, ["BUILD_ENTRY_CHECKED", "BRANCH_ORDERED"]))
        self.assertEqual(self.outbox_rows(), 0)
        self.assertNotIn("BRANCH_ORDERED", [k for k, _ in self.take_in(T0)])

    def test_the_outbox_rows_carry_the_now_of_the_flag_as_their_queued_time(self):
        now = T0 + 12345
        self.call(self.build.main, self.path, "entry", self.file("f.json", dict(self.facts(), now=5)), "--now", now, "--queue")
        con = sqlite3.connect(self.path)
        try:
            rows = con.execute("SELECT created_ts, updated_ts FROM outbox ORDER BY id").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [(now, now), (now, now)])

    def test_a_pass_with_queue_puts_both_in_the_outbox_and_the_ledger_after_replay(self):
        self.call(self.build.main, self.path, "entry", self.file("f.json", self.facts()), "--now", T0, "--queue")
        self.assertEqual(self.outbox_rows(), 2)
        events = self.take_in(T0)
        self.assertEqual([k for k, _ in events][-2:], ["BUILD_ENTRY_CHECKED", "BRANCH_ORDERED"])
        self.assertEqual(events[-1][1]["base"], self.base)

    def test_the_order_is_stamped_with_now_from_the_flag_not_from_the_file(self):
        code, printed = self.call(self.build.main, self.path, "entry", self.file("f.json", dict(self.facts(), now=5)), "--now", T0 + 77)
        self.assertEqual(code, 0)
        self.assertEqual([(e["ts"], e["source_id"]) for e in printed], [(T0 + 77, "1712:entry:%d" % (T0 + 77)), (T0 + 77, "1712:branch:%d" % (T0 + 77))])

    def test_the_base_printed_is_the_main_sha_of_the_file(self):
        other = "e" * 40
        _, printed = self.call(self.build.main, self.path, "entry", self.file("f.json", self.facts(main_sha=other)), "--now", T0)
        self.assertEqual(printed[1]["event"]["base"], other)

    def test_a_short_main_sha_is_exit_2_with_the_message_and_nothing_is_ordered(self):
        for bad in (self.base[:12], self.base.upper(), self.base + "0", None, 7):
            with self.subTest(bad=bad):
                code, err = self.stderr_of(self.path, "entry", self.file("f.json", self.facts(main_sha=bad)), "--now", T0, "--queue")
                self.assertEqual(code, 2)
                self.assertEqual(err.strip(), "ValueError: entry facts need ticket.id and main_sha (the full sha of the latest main)")
                self.assertEqual(self.outbox_rows(), 0)

    def test_a_missing_ticket_id_is_exit_2_with_the_same_message(self):
        t = self.entry_facts()["ticket"]
        t["id"] = ""
        code, err = self.stderr_of(self.path, "entry", self.file("f.json", self.facts(ticket=t)), "--now", T0, "--queue")
        self.assertEqual(code, 2)
        self.assertIn("entry facts need ticket.id and main_sha", err)
        self.assertEqual(self.outbox_rows(), 0)

    def test_a_refusal_prints_one_envelope_and_exit_1_and_queues_just_that_one(self):
        code, printed = self.call(self.build.main, self.path, "entry", self.file("f.json", self.facts(merged=[])), "--now", T0, "--queue")
        self.assertEqual((code, [e["event"]["kind"] for e in printed]), (1, ["BUILD_ENTRY_CHECKED"]))
        self.assertEqual(printed[0]["event"]["failing"], [{"check": "dependencies", "why": "not merged yet: 1700"}])
        self.assertEqual(self.outbox_rows(), 1)

    def test_the_next_try_after_a_refusal_in_a_later_second_orders_the_branch(self):
        self.call(self.build.main, self.path, "entry", self.file("a.json", self.facts(merged=[])), "--now", T0, "--queue")
        code, _ = self.call(self.build.main, self.path, "entry", self.file("b.json", self.facts()), "--now", T0 + 1, "--queue")
        self.assertEqual(code, 0)
        events = self.take_in(T0 + 1)
        self.assertEqual([b["result"] for k, b in events if k == "BUILD_ENTRY_CHECKED"], ["fail", "pass"])
        self.assertEqual([b["branch"] for k, b in events if k == "BRANCH_ORDERED"], ["row-1712"])

    def test_the_same_pass_twice_in_one_second_is_refused_by_the_outbox_exit_2(self):
        f = self.file("f.json", self.facts())
        self.call(self.build.main, self.path, "entry", f, "--now", T0, "--queue")
        code, _ = self.call(self.build.main, self.path, "entry", self.file("g.json", self.facts(main_sha="f" * 40)), "--now", T0, "--queue")
        self.assertEqual(code, 2)
        self.assertEqual([b["base"] for k, b in self.take_in(T0) if k == "BRANCH_ORDERED"], [self.base])


for _name in [n for n in dir(pw.Wired) if n.startswith("test_") and n not in vars(Command)]:
    setattr(Command, _name, None)                  # the row's own tests are run in their own file, not again here


if __name__ == "__main__":
    unittest.main()
