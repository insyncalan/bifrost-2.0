"""Row 1968 (G11, V1 gap C-exit-writer): exit_tick has a live BUILD_EXIT_CHECKED writer and a named Ready for QA signal source.
Everything runs on temp files and an in-test sqlite ledger file: no live KV, no GitHub, no Dum-E, no wo.py, no network.
The signal source is the READY_FOR_QA event the Collector makes, as the feed keeps it in its run log (feed.run_once trigger_log, one json line per run written by tools/feed_events.py --run-log);
the ticket's stage comes from the ledger; no row field is read or added."""
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import db, ledger  # noqa: E402
import exit_tick  # noqa: E402

H1, H2 = "a" * 40, "b" * 40
URL = "https://github.com/insyncalan/bifrost-2.0/pull/%d"
NAMED = ["engine/tests/test_x.py::A::test_1"]


def facts(ticket, head, scan="clean", pr=7):
    sig = {"head": head, "pr": pr, "ticket": ticket, "actor": "builder-login", "time": "t"}
    return {"ticket": ticket, "head": head, "ready_for_qa": sig, "named_tests": NAMED, "tests_in_change": NAMED, "tests_changed": NAMED,
            "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": scan}}


def trig(ticket, head, pr, actor="builder-login", time="2026-12-02T20:00:00+04:00"):
    return {"name": "READY_FOR_QA", "ticket": ticket, "head_sha": head, "actor": actor, "time": time, "evidence": URL % pr, "event_id": "github:pr:%d:ready:%s:%s" % (pr, head, time)}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = []

    def p(self, name):
        return os.path.join(self.tmp.name, name)

    def ledger_at_stage2(self, tickets, builders=None):
        """a ledger FILE with each ticket at stage 2 (Build), through real submits; builders {ticket: name} as the BOARD_SET team order the builder assignment queues"""
        con = db.migrate(db.connect(self.p("ledger.db")))
        for t in tickets:
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"}), 1):
                out = ledger.submit(con, {"ticket": t, "source": "gh", "source_id": "%s-%d" % (t, i), "event": e, "actor": "dume", "role": "Builder", "ts": i}, writer="Builder")
                self.assertEqual(out["status"], "accepted", out)
        for t, b in (builders or {}).items():
            ledger.outbox_put(con, t, "BOARD_SET", {"field": "team", "value": b}, "BOARD_SET:%s:team:%s" % (t, b), 5)
        con.commit()
        con.close()
        return self.p("ledger.db")

    def runlog(self, *runs):
        """the feed run log: one json line per run, each with its trigger_log"""
        with open(self.p("runs.jsonl"), "w") as f:
            for i, log in enumerate(runs):
                f.write(json.dumps({"poll": "ok", "trigger": {"READY_FOR_QA": len(log)}, "trigger_log": log, "ts": 1000 + i}) + "\n")
        return self.p("runs.jsonl")

    def write_json(self, name, obj):
        Path(self.p(name)).write_text(json.dumps(obj))
        return self.p(name)

    def rows(self, sql, args=()):
        con = sqlite3.connect(self.p("ledger.db"))
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def main(self, args):
        return exit_tick.main(args, out=self.out.append)


class Writer(Base):
    def test_apply_writes_one_row_per_ticket_and_head(self):
        dbp = self.ledger_at_stage2(["1968", "1969"], {"1968": "Cap", "1969": "Parker"})
        log = self.runlog([trig("1968", H1, 7), trig("1969", H2, 8)])
        fp = self.write_json("facts.json", {"1968": facts("1968", H1, "dirty"), "1969": facts("1969", H2, "dirty", 8)})
        args = ["--runlog", log, "--db", dbp, "--facts", fp, "--done", self.p("done.json"), "--apply"]
        self.assertEqual(self.main(args), 0, self.out)
        jobs = self.rows("SELECT ticket, idem_key FROM outbox WHERE kind = 'EXIT_CHECK_JOB' ORDER BY ticket")
        self.assertEqual(jobs, [("1968", "EXIT_CHECK_JOB:1968:" + H1[:8]), ("1969", "EXIT_CHECK_JOB:1969:" + H2[:8])])
        ev = self.rows("SELECT ticket, head, result, writer FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED' ORDER BY ticket")
        self.assertEqual(ev, [("1968", H1, "fail", "Dum-E"), ("1969", H2, "fail", "Dum-E")])
        self.assertIn("exit_tick tickets=2 checked=2 jobs=2 written=2 not_checked=0", self.out)
        # a repeat (same done file, then even with the done file gone): 0 new rows, 0 new events
        self.out.clear()
        self.assertEqual(self.main(args), 0, self.out)
        os.remove(self.p("done.json"))
        self.out.clear()
        self.main(args)
        self.assertEqual(len(self.rows("SELECT 1 FROM outbox WHERE kind = 'EXIT_CHECK_JOB'")), 2)
        self.assertEqual(len(self.rows("SELECT 1 FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED'")), 2)

    def test_no_writer_is_still_refused_and_the_summary_names_the_writer(self):
        dbp = self.ledger_at_stage2(["1968"], {"1968": "Cap"})
        log = self.runlog([trig("1968", H1, 7)])
        fp = self.write_json("facts.json", {"1968": facts("1968", H1, "dirty")})
        # no --db and no injected writer: the old REFUSED line, the old summary, nothing written
        tf = self.write_json("tickets.json", {"1968": {"stage": 2, "ready_for_qa": {"head": H1, "pr": 7, "ticket": "1968", "actor": "a", "time": "t"}, "builder": "Cap"}})
        self.assertEqual(self.main(["--tickets", tf, "--facts", fp, "--done", self.p("done.json"), "--apply"]), 2)
        self.assertEqual(self.out, [exit_tick.REFUSED_APPLY, exit_tick.NO_COUNTS])
        self.assertEqual(self.rows("SELECT 1 FROM outbox WHERE kind = 'EXIT_CHECK_JOB'"), [])
        # with --db the writer is named: one line says which, and the one summary line carries written=<n>
        self.out.clear()
        self.assertEqual(self.main(["--runlog", log, "--db", dbp, "--facts", fp, "--done", self.p("done.json"), "--apply"]), 0, self.out)
        self.assertEqual([x for x in self.out if x.startswith("REFUSED")], [])
        named = [x for x in self.out if x.startswith("exit_tick writer=")]
        self.assertEqual(named, ["exit_tick writer=ledger-event+outbox-job"])
        summ = [x for x in self.out if re.match(r"^exit_tick tickets=\d+ checked=\d+ jobs=\d+ written=\d+ not_checked=\d+$", x)]
        self.assertEqual(summ, ["exit_tick tickets=1 checked=1 jobs=1 written=1 not_checked=0"])
        # --runlog without --db has no stage to read: NOT CHECKED, exit 2, never driven; --tickets and --runlog together are refused
        self.out.clear()
        self.assertEqual(self.main(["--runlog", log, "--facts", fp]), 2)
        self.assertEqual(self.main(["--runlog", log, "--tickets", tf, "--db", dbp]), 2)


class Source(Base):
    def test_tickets_input_comes_from_the_ready_for_qa_event_not_a_row_field(self):
        dbp = self.ledger_at_stage2(["1968", "1969"], {"1968": "Cap"})
        # two runs; the LATEST event of 1968 (second run, head H2) wins; the tickets file shape is the one drive_exit reads
        log = self.runlog([trig("1968", H1, 7, "old"), trig("1969", H2, 8, "x", "T9")], [trig("1968", H2, 9, "newer", "T2")])
        con = sqlite3.connect("file:%s?mode=ro" % dbp, uri=True)
        con.row_factory = sqlite3.Row
        tickets, nc = exit_tick.tickets_from_runlog(log, con)
        con.close()
        self.assertEqual(nc, [])
        self.assertEqual(tickets["1968"], {"stage": 2, "ready_for_qa": {"head": H2, "pr": 9, "ticket": "1968", "actor": "newer", "time": "T2"}, "builder": "Cap"})
        self.assertEqual(tickets["1969"]["ready_for_qa"], {"head": H2, "pr": 8, "ticket": "1969", "actor": "x", "time": "T9"})
        self.assertIsNone(tickets["1969"]["builder"])
        self.assertEqual(sorted(tickets), ["1968", "1969"])
        # the dry CLI run reads the same log and the ledger, writes nothing
        before = {n: Path(self.p(n)).read_bytes() for n in os.listdir(self.tmp.name)}
        fp = self.write_json("facts.json", {})
        before[os.path.basename(fp)] = Path(fp).read_bytes()
        self.assertEqual(self.main(["--runlog", log, "--db", dbp, "--facts", fp]), 2)
        self.assertEqual({n: Path(self.p(n)).read_bytes() for n in before}, before)
        # no row field is read or added: the KV row fields are not named in the source of the producer
        src = Path(exit_tick.__file__).read_text()
        self.assertNotIn("kv_ledger", src)

    def test_no_event_or_a_short_head_is_not_checked(self):
        dbp = self.ledger_at_stage2(["1968", "1969", "1970", "1971"], {"1968": "Cap", "1969": "Cap", "1970": "Cap", "1971": "Cap"})
        short = trig("1969", "abc1234", 8)
        nopr = dict(trig("1970", H2, 9), evidence="not a pull request url")
        log = self.runlog([trig("1968", H1, 7), short, nopr])      # 1971: no event at all
        fp = self.write_json("facts.json", {t: facts(t, H1, "dirty") for t in ("1968", "1969", "1970", "1971")})
        self.assertEqual(self.main(["--runlog", log, "--db", dbp, "--facts", fp, "--done", self.p("done.json"), "--apply"]), 2, self.out)
        nc = sorted(x for x in self.out if x.startswith("NOT CHECKED"))
        self.assertEqual(len(nc), 3, nc)
        for t in ("1969", "1970", "1971"):
            self.assertTrue(any("ticket %s:" % t in x for x in nc), (t, nc))
        # only 1968 is driven: one event, one job
        self.assertEqual([r[0] for r in self.rows("SELECT ticket FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED'")], ["1968"])
        self.assertEqual([r[0] for r in self.rows("SELECT ticket FROM outbox WHERE kind = 'EXIT_CHECK_JOB'")], ["1968"])
        self.assertIn("exit_tick tickets=1 checked=1 jobs=1 written=1 not_checked=3", self.out)
        # a run log line that is not json is NOT CHECKED for the source, nothing driven, exit 2
        Path(self.p("runs.jsonl")).write_text(json.dumps({"trigger_log": []}) + "\nnot json\n" + json.dumps({"trigger_log": []}) + "\n")
        self.out.clear()
        self.assertEqual(self.main(["--runlog", self.p("runs.jsonl"), "--db", dbp, "--facts", fp]), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED") for x in self.out), self.out)
        self.assertIn(exit_tick.NO_COUNTS, self.out)


class PrNumber(Base):
    """Romanoff 02-12 21:16: the PR number is the one in the event id pr:<n>:ready (collector.py:108); the evidence url is the cross-check; a mismatch or no id is NOT CHECKED."""

    def drive(self, entry):
        dbp = self.ledger_at_stage2(["1968"], {"1968": "Cap"})
        fp = self.write_json("facts.json", {"1968": facts("1968", H1, "dirty")})
        rc = self.main(["--runlog", self.runlog([entry]), "--db", dbp, "--facts", fp, "--done", self.p("done.json"), "--apply"])
        return rc, [r[0] for r in self.rows("SELECT ticket FROM outbox WHERE kind = 'EXIT_CHECK_JOB'")]

    def fresh(self):
        self.tmp.cleanup()
        self.tmp = tempfile.TemporaryDirectory()
        self.out.clear()

    def test_the_pr_number_comes_from_the_event_id_and_the_url_must_agree(self):
        rc, jobs = self.drive(trig("1968", H1, 7))
        self.assertEqual((rc, jobs), (0, ["1968"]), self.out)
        self.fresh()
        rc, jobs = self.drive(dict(trig("1968", H1, 7), evidence=URL % 8))      # the url names another PR than the id
        self.assertEqual((rc, jobs), (2, []), self.out)
        self.assertTrue(any(x.startswith("NOT CHECKED") and "1968" in x for x in self.out), self.out)

    def test_an_event_with_no_id_or_an_id_that_is_not_a_ready_id_is_not_checked(self):
        for bad in (None, "github:pr:7:queued:" + H1, "github:pr:x:ready:" + H1, "pr:7:ready:" + H1):
            self.fresh()
            rc, jobs = self.drive(dict(trig("1968", H1, 7), event_id=bad))
            self.assertEqual((rc, jobs), (2, []), (bad, self.out))
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in self.out), (bad, self.out))

    def test_the_feed_run_log_entry_carries_the_event_id(self):
        from unittest import mock
        from bifrost import feed
        con = db.migrate(db.connect(self.p("feed.db")))
        ev = dict(trig("1968", H1, 7), source="github", source_id="pr:7:ready:" + H1)
        item = {"id": "106", "type": "PullRequestEvent", "created_at": "2026-12-02T08:00:00Z", "actor": {"login": "builder"}, "repo": {"name": "r/r"}, "payload": {}}
        fetch = lambda repo, etag, page: {"status": 200, "etag": "e2", "poll_interval": 60, "items": [item] if page == 1 else [], "next_page": None}  # noqa: E731
        with mock.patch.object(feed, "Collector") as K:
            K.return_value.pr_row, K.return_value.skipped = {}, []
            K.return_value.ingest.return_value = [ev]
            c = feed.run_once(con, fetch, "r/r", {"last_id": 0, "etag": None}, 5000)
        self.assertEqual([t.get("event_id") for t in c["trigger_log"]], [ev["event_id"]], c)


class Hawkeye(Base):
    """PR #778 read, Hawkeye 21:38: (2) a re-run after a lost done-file save must not make rejected rows or lose the fail job; (3) the READY_FOR_QA event's head and PR reach the check."""

    def args(self, dbp, log, fp):
        return ["--runlog", log, "--db", dbp, "--facts", fp, "--done", self.p("done.json"), "--apply"]

    def test_a_rerun_after_a_lost_done_file_makes_no_rejected_row_and_loses_no_job(self):
        from unittest import mock
        dbp = self.ledger_at_stage2(["1968"], {"1968": "Cap"})
        log = self.runlog([trig("1968", H1, 7)])
        fp = self.write_json("facts.json", {"1968": facts("1968", H1, "dirty")})
        args = self.args(dbp, log, fp)

        def dead_job_writer(con, now):
            def write(item):
                raise RuntimeError("the job row was not written")
            return write
        with mock.patch.object(exit_tick.time, "time", lambda: 1000), mock.patch.object(exit_tick, "outbox_job_writer", dead_job_writer):
            self.assertEqual(self.main(args), 2, self.out)      # the event went in, the job did not: not a done check
        self.assertFalse(os.path.exists(self.p("done.json")))
        self.assertEqual(len(self.rows("SELECT 1 FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED'")), 1)
        self.assertEqual(self.rows("SELECT 1 FROM outbox WHERE kind = 'EXIT_CHECK_JOB'"), [])
        self.out.clear()
        with mock.patch.object(exit_tick.time, "time", lambda: 2000):      # the next run, a later clock, no done file
            self.assertEqual(self.main(args), 0, self.out)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM rejected"), [(0,)])
        self.assertEqual(len(self.rows("SELECT 1 FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED'")), 1)      # one event, never a second
        self.assertEqual([r[0] for r in self.rows("SELECT idem_key FROM outbox WHERE kind = 'EXIT_CHECK_JOB'")], ["EXIT_CHECK_JOB:1968:" + H1[:8]])      # the fail job is not lost
        self.assertIn("exit_tick tickets=1 checked=1 jobs=1 written=1 not_checked=0", self.out)

    def test_facts_for_another_head_or_pr_than_the_event_are_not_checked(self):
        dbp = self.ledger_at_stage2(["1968", "1969", "1970"], {"1968": "Cap", "1969": "Cap", "1970": "Cap"})
        log = self.runlog([trig("1968", H1, 7), trig("1969", H1, 8), trig("1970", H1, 9)])
        other_pr = facts("1968", H1, "dirty")
        other_pr["ready_for_qa"] = dict(other_pr["ready_for_qa"], pr=99)      # same head, another PR
        fp = self.write_json("facts.json", {"1968": other_pr, "1969": facts("1969", H2, "dirty"), "1970": facts("1970", H1, "clean")})
        facts_ok = facts("1970", H1, "clean")
        facts_ok["ready_for_qa"] = dict(facts_ok["ready_for_qa"], pr=9)
        self.write_json("facts.json", {"1968": other_pr, "1969": facts("1969", H2, "dirty"), "1970": facts_ok})
        self.assertEqual(self.main(self.args(dbp, log, fp)), 2, self.out)
        nc = sorted(x for x in self.out if x.startswith("NOT CHECKED"))
        self.assertEqual(len(nc), 2, self.out)
        self.assertIn("ticket 1968: the facts name PR 99, the READY_FOR_QA event names PR 7", nc[0])
        self.assertIn("ticket 1969: the facts are for head bbbbbbbb, the READY_FOR_QA event is for head aaaaaaaa", nc[1])
        self.assertEqual(self.rows("SELECT ticket FROM event_log WHERE kind = 'BUILD_EXIT_CHECKED' ORDER BY ticket"), [("1970",)])      # only the agreeing ticket is checked and written
        self.assertEqual(self.rows("SELECT ticket FROM outbox WHERE kind = 'EXIT_CHECK_JOB'"), [])      # 1970 passes: no job; the two NOT CHECKED have none


class Honesty(unittest.TestCase):
    def test_the_pinned_refusal_tests_are_converted_not_deleted(self):
        """The REFUSED tests of test_exit_tick.py are neither deleted, skipped nor edited: a run with no writer named is still REFUSED (the text is unchanged), WRITER is still None as shipped."""
        text = Path(HERE, "test_exit_tick.py").read_text()
        self.assertIn("def test_apply_is_not_wired_yet(self):", text)
        self.assertIn("REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named", text)
        self.assertNotRegex(text, r"@(unittest\.)?skip|skipTest|expectedFailure")
        self.assertNotRegex(Path(HERE, "test_exit_tick_run.py").read_text(), r"@(unittest\.)?skip|skipTest|expectedFailure")
        self.assertEqual(exit_tick.REFUSED_APPLY, "REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named")
        self.assertIsNone(exit_tick.WRITER)
        out = []
        with tempfile.TemporaryDirectory() as d:
            tf = os.path.join(d, "t.json")
            Path(tf).write_text("{}")
            self.assertEqual(exit_tick.main(["--tickets", tf, "--done", os.path.join(d, "done.json"), "--apply"], out=out.append), 2)
        self.assertEqual(out, [exit_tick.REFUSED_APPLY, exit_tick.NO_COUNTS])


if __name__ == "__main__":
    unittest.main()
