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



class Source(Base):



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
