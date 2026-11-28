"""P1 done contract (docs/implementation-plan.md, "P1 Ledger, event store and the Dum-E gateway"): one append-only event ledger, one writer (Dum-E), nothing lost in an outage.
Each class is one numbered line of the plan's Done list (D1 to D9), then the "New" lines that the Done list does not number (N10 to N14). Design: docs/Bifrost 2.0 Framework Design.md, "The ledger".
The gateway is bifrost/dume.py; its tables come from migration 0008 (event_log, ticket_state, inbox; outbox and rejected are the ones of 0002).
LIMIT of these tests: they prove the store and the gateway in this repo with the built-in fold; the live Dum-E on the tower is not touched until P11, and the state engine (decide.mjs) is P2."""
import hashlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

T0 = 1_795_000_000            # a fixed "now" (seconds); the gateway never reads the real clock in these tests
MIN = 60


def env(ticket="1712", seq=1, kind="TICKET_CREATED", sid=None, ts=T0, **kw):
    """One envelope of the design: ticket, sequence number, event id (source + source id), event name, stage, actor, role, time; the rest by keyword."""
    out = {"ticket": ticket, "seq": seq, "source": "engine", "source_id": sid or f"{ticket}-{seq}", "event": {"kind": kind},
           "stage": 0, "actor": "dume-bot", "role": "Engine", "ts": ts}
    out.update(kw)
    return out


class Case(unittest.TestCase):
    def setUp(self):
        from bifrost import dume
        self.dume = dume
        self.dir = tempfile.TemporaryDirectory(prefix="p1-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.alerts = []
        self.gw = self.open()

    def open(self, **kw):
        kw.setdefault("now", lambda: T0)
        kw.setdefault("alert", self.alerts.append)
        gw = self.dume.Gateway(self.path, **kw)
        self.addCleanup(gw.close)
        return gw

    def n(self, table, where="1=1"):
        con = sqlite3.connect(self.path)
        try:
            return con.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]
        finally:
            con.close()

    def counts(self):
        return {t: self.n(t) for t in ("event_log", "ticket_state", "rejected", "inbox", "outbox")}


class D1Duplicate(Case):
    def test_duplicate_the_same_event_id_twice_is_one_row_and_the_second_answer_is_duplicate(self):
        first = self.gw.append(env())
        self.assertEqual((first["status"], first["seq"]), ("accepted", 1), first)
        before = self.counts()
        second = self.gw.append(env())
        self.assertEqual((second["status"], second["seq"]), ("duplicate", 1), second)
        self.assertEqual(self.counts(), before)                       # nothing written, not even a rejection
        self.assertEqual(self.n("event_log"), 1)

    def test_duplicate_a_duplicate_is_told_even_when_the_ticket_has_moved_on(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="READY_CHECK_FAILED"))
        again = self.gw.append(env())                                 # seq 1 is stale by now: the id is known, so it is a duplicate, not a conflict
        self.assertEqual((again["status"], again["seq"]), ("duplicate", 1), again)
        self.assertEqual(self.n("event_log"), 2)


class D2Rejected(Case):
    def test_rejected_the_same_id_with_other_content_is_refused_and_listed_in_rejected(self):
        self.gw.append(env())
        before = self.counts()
        got = self.gw.append(env(kind="READY_CHECK_PASSED"))          # the same source + source id, another event
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("engine:1712-1", got["reason"])
        self.assertIn("other content", got["reason"])
        after = self.counts()
        self.assertEqual(after["event_log"], before["event_log"])
        self.assertEqual(after["rejected"], before["rejected"] + 1)
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        reason, payload = con.execute("SELECT reason, payload FROM rejected WHERE id = ?", (got["rejected_id"],)).fetchone()
        self.assertEqual(reason, got["reason"])
        self.assertEqual(json.loads(payload)["event"], {"kind": "READY_CHECK_PASSED"})      # listed whole: what was refused can be read

    def test_rejected_other_content_is_any_field_of_the_envelope_not_only_the_event(self):
        self.gw.append(env(result="pass", evidence="run 1"))
        for change in ({"result": "fail"}, {"evidence": "run 2"}, {"actor": "someone-else"}, {"head": "a" * 40}, {"ts": T0 - 5}):
            with self.subTest(change=change):
                got = self.gw.append(env(**{"result": "pass", "evidence": "run 1", **change}))
                self.assertEqual(got["status"], "rejected", got)
        self.assertEqual(self.n("event_log"), 1)


    def test_rejected_stage_0_and_no_stage_are_other_content(self):
        """0 is a stage (Backlog), not "nothing given": the same id once with stage 0 and once with no stage is other content (the reader's finding 1, 27-11 00:04)."""
        self.gw.append(env(stage=0))
        e = env()
        del e["stage"]
        got = self.gw.append(e)
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("other content", got["reason"])
        e = env(seq=2, sid="s2", kind="QA_CHECK_RESULT", finished_ts=1)
        self.assertEqual(self.gw.append(e)["status"], "accepted")
        self.assertEqual(self.gw.append(env(seq=2, sid="s2", kind="QA_CHECK_RESULT", finished_ts=True))["status"], "rejected")      # True is not 1 either
        self.assertEqual(self.gw.append(env(seq=2, sid="s2", kind="QA_CHECK_RESULT", finished_ts=1, outside_pipeline=False))["status"], "duplicate")      # false is the same as not given
        self.assertEqual(self.n("event_log"), 2)


class D3Stale(Case):
    def test_stale_an_append_with_a_stale_seq_is_refused_and_nothing_is_written(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="READY_CHECK_FAILED"))
        before = self.counts()
        got = self.gw.append(env(seq=2, kind="READY_CHECK_PASSED", sid="1712-other"))      # read at seq 1, another event came in
        self.assertEqual(got["status"], "conflict", got)
        self.assertEqual(got["last_seq"], 2)
        self.assertEqual(self.counts(), before)                       # nothing written anywhere
        self.assertEqual(self.gw.state("1712")["seq"], 2)

    def test_stale_a_seq_ahead_of_the_ticket_is_a_conflict_too(self):
        self.gw.append(env())
        before = self.counts()
        got = self.gw.append(env(seq=3, sid="1712-x"))
        self.assertEqual((got["status"], got["last_seq"]), ("conflict", 1), got)
        self.assertEqual(self.counts(), before)

    def test_stale_two_gateways_on_one_file_only_one_of_two_racing_appends_lands(self):
        other = self.open()
        self.gw.append(env())
        a = self.gw.append(env(seq=2, sid="a"))
        b = other.append(env(seq=2, sid="b"))
        self.assertEqual(sorted([a["status"], b["status"]]), ["accepted", "conflict"])
        self.assertEqual(self.n("event_log"), 2)


class D4Ir2(Case):
    def test_ir2_a_writer_that_is_not_dume_is_refused(self):
        for who in ("Scheduler", "Engine", "wanda", "dum-e", "", None):
            with self.subTest(writer=who):
                gw = self.open(writer=who)
                before = self.n("event_log")
                got = gw.append(env(sid=f"w-{who}"))
                self.assertEqual(got["status"], "rejected", got)
                self.assertIn("IR-2", got["reason"])
                self.assertEqual(self.n("event_log"), before)
        self.assertEqual(self.n("ticket_state"), 0)

    def test_ir2_the_database_refuses_a_row_written_around_the_gateway(self):
        self.gw.append(env())
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        cols = [r[1] for r in con.execute("PRAGMA table_info(event_log)")]
        self.assertIn("writer", cols)
        row = dict(zip(cols, con.execute("SELECT * FROM event_log").fetchone()))
        row.update(id=None, seq=2, event_id="engine:forged", source_id="forged", writer="Scheduler")
        with self.assertRaises(sqlite3.DatabaseError):
            con.execute(f"INSERT INTO event_log ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [row[c] for c in cols])
        self.assertEqual(self.n("event_log"), 1)

    def test_ir2_one_write_path_no_other_module_inserts_into_the_ledger(self):
        holders = sorted(p.name for p in (ENGINE / "bifrost").glob("*.py") if re.search(r"INSERT\s+(OR\s+\w+\s+)?INTO\s+(event_log|ticket_state)\b", p.read_text(encoding="utf-8")))
        self.assertEqual(holders, ["dume.py"])

    def test_ir2_the_ledger_is_append_only_at_the_database(self):
        self.gw.append(env())
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        for sql in ("UPDATE event_log SET kind = 'X'", "DELETE FROM event_log", "INSERT OR REPLACE INTO event_log SELECT * FROM event_log"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.DatabaseError):
                con.execute(sql)
        self.assertEqual(self.n("event_log", "kind = 'TICKET_CREATED'"), 1)


class D5Future(Case):
    def test_future_an_event_11_minutes_in_the_future_is_refused_and_listed(self):
        before = self.counts()
        got = self.gw.append(env(ts=T0 + 11 * MIN))
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("future", got["reason"])
        after = self.counts()
        self.assertEqual((after["event_log"], after["rejected"]), (before["event_log"], before["rejected"] + 1))

    def test_future_the_limit_is_10_minutes(self):
        self.assertEqual(self.dume.FUTURE_LIMIT, 600)
        self.assertEqual(self.gw.append(env(ts=T0 + 600))["status"], "accepted")
        self.assertEqual(self.gw.append(env(seq=2, ts=T0 + 601))["status"], "rejected")
        self.assertEqual(self.gw.append(env(seq=2, ts=T0 - 86400 * 30))["status"], "accepted")      # the past is a fact (a catch-up read), never refused for its age


CHILD = """
import os, sys
sys.path.insert(0, {engine!r})
from bifrost import dume
class Dies(dume.Gateway):
    seen = 0
    def _between(self, env):                  # the gateway's seam: after the event row is inserted, before the ticket row and the queue mark
        Dies.seen += 1
        if Dies.seen == {k}:
            os.kill(os.getpid(), 9)
gw = Dies({path!r}, now=lambda: {now})
print(gw.replay())
"""


class D6Kill(Case):
    N, K = 40, 17

    def fill(self):
        for i in range(1, self.N + 1):
            queue = "inbox" if i % 2 else "outbox"
            e = env(ticket=str(2000 + i % 5), kind="QA_CHECK_RESULT", sid=f"ev-{i}", source="github" if queue == "inbox" else "engine", ts=T0 - 100 + i)
            del e["seq"]                                               # a queued fact takes the next number of its ticket when it is replayed
            if queue == "inbox":
                self.assertEqual(self.gw.take_in(e, T0), "queued")
            else:
                self.assertEqual(self.dume.queue_out(self.path, e, T0), "queued")
        self.gw.close()

    def test_kill_a_kill_in_the_middle_of_a_replay_leaves_no_half_event(self):
        self.fill()
        run = subprocess.run([sys.executable, "-c", CHILD.format(engine=str(ENGINE), k=self.K, path=self.path, now=T0)], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, -signal.SIGKILL, run.stderr[-800:])
        done = self.n("inbox", "status = 'done'") + self.n("outbox", "status = 'sent'")
        self.assertEqual(done, self.K - 1)                             # every event before the kill is whole, the one it hit is not there at all
        self.assertEqual(self.n("event_log"), self.K - 1)
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COALESCE(SUM(seq), 0) FROM ticket_state").fetchone()[0], self.K - 1)      # each ticket row is at its last event
        gw = self.open()
        self.assertEqual(gw.self_check(), [])
        self.assertEqual(gw.verify_backup(), [])                       # the backup caught up when the file was opened again
        left = gw.replay()
        self.assertEqual(left["applied"], self.N - self.K + 1, left)
        self.assertEqual(self.n("event_log"), self.N)
        self.assertEqual(self.n("event_log"), con.execute("SELECT count(DISTINCT event_id) FROM event_log").fetchone()[0])
        self.assertEqual(gw.replay()["applied"], 0)                    # a second replay changes nothing

    def test_kill_a_replay_is_in_the_order_the_events_came(self):
        self.fill()
        gw = self.open()
        gw.replay()
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        ids = [r[0] for r in con.execute("SELECT source_id FROM event_log ORDER BY id")]
        inbox = [i for i in ids if int(i[3:]) % 2]
        outbox = [i for i in ids if not int(i[3:]) % 2]
        self.assertEqual(inbox, sorted(inbox, key=lambda s: int(s[3:])))
        self.assertEqual(outbox, sorted(outbox, key=lambda s: int(s[3:])))
        for t, last in con.execute("SELECT ticket, max(seq) FROM event_log GROUP BY ticket"):
            self.assertEqual([r[0] for r in con.execute("SELECT seq FROM event_log WHERE ticket = ? ORDER BY id", (t,))], list(range(1, last + 1)))


class D7Rebuild(Case):
    def test_rebuild_a_rebuild_of_10000_events_equals_the_live_table(self):
        gw = self.open(durable=False, backup=False)                    # speed only: the same code path, no fsync per event
        seq = {}
        for i in range(10_000):
            t = str(3000 + (i * 7919) % 400)
            seq[t] = seq.get(t, 0) + 1
            kind = "TICKET_CREATED" if seq[t] == 1 else ("HOLD_SET", "HOLD_RELEASED", "QA_CHECK_RESULT", "HEAD_CHANGED")[i % 4]
            got = gw.append(env(ticket=t, seq=seq[t], kind=kind, sid=f"e{i}", stage=min(6, seq[t] // 4), ts=T0 - 10_000 + i, head=hashlib.sha1(str(i).encode()).hexdigest()))
            self.assertEqual(got["status"], "accepted", got)
        self.assertEqual((self.n("event_log"), self.n("ticket_state")), (10_000, 400))
        self.assertEqual(gw.self_check(), [])
        live, again = gw.rebuild()
        self.assertEqual(len(live), 400)
        self.assertEqual(live, again)

    def test_rebuild_a_row_changed_by_hand_is_found_by_the_self_check_and_put_right_by_the_rebuild(self):
        for i in range(1, 6):
            self.gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "QA_CHECK_RESULT", stage=min(i, 3)))
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        con.execute("UPDATE ticket_state SET stage = 6 WHERE ticket = '1712'")
        con.commit()
        found = self.gw.self_check()
        self.assertEqual(len(found), 1, found)
        self.assertIn("1712", found[0])
        self.assertIn("stage", found[0])
        live, again = self.gw.rebuild()
        self.assertNotEqual(live, again)
        self.assertEqual(self.gw.state("1712")["stage"], 3)
        self.assertEqual(self.gw.self_check(), [])


class D8Outbox(Case):
    def queued(self, age):
        e = env(sid=f"q-{age}")
        del e["seq"]
        self.dume.queue_out(self.path, e, T0 - age)

    def test_outbox_an_outbox_item_older_than_15_minutes_gives_one_alert_line(self):
        self.assertEqual(self.dume.QUEUE_ALERT_AGE, 900)
        self.queued(14 * MIN)
        self.assertEqual(self.gw.watch(), [])
        self.assertEqual(self.alerts, [])
        self.queued(16 * MIN)
        self.queued(40 * MIN)
        lines = self.gw.watch()
        self.assertEqual(len(lines), 1, lines)                         # one line for the queue, not one per item
        self.assertEqual(self.alerts, lines)
        self.assertRegex(lines[0], r"outbox: 2 of 3 waiting more than 15 min, the oldest 40 min")
        self.assertTrue(lines[0].startswith("Dum-E queue alert for the head: outbox: "), lines[0])
        self.assertNotIn("\n", lines[0])
        self.assertEqual(self.gw.watch(), [])                          # told once while it lasts
        self.assertEqual(len(self.alerts), 1)

    def test_outbox_the_alert_comes_again_after_the_queue_was_drained_and_grew_old_again(self):
        self.queued(16 * MIN)
        self.assertEqual(len(self.gw.watch()), 1)
        self.gw.replay()
        self.assertEqual(self.gw.watch(), [])
        self.queued(17 * MIN)
        self.assertEqual(len(self.gw.watch()), 1)
        self.assertEqual(len(self.alerts), 2)

    def test_outbox_an_item_waiting_exactly_15_minutes_does_not_alert_and_one_second_more_does(self):
        self.queued(15 * MIN)
        self.assertEqual(self.gw.watch(), [])
        self.assertEqual(self.alerts, [])
        self.queued(15 * MIN + 1)
        lines = self.gw.watch()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"outbox: 1 of 2 waiting more than 15 min")

    def test_outbox_the_inbox_is_watched_the_same_way(self):
        e = env(sid="in-1", source="github")
        del e["seq"]
        self.gw.take_in(e, T0 - 20 * MIN)
        lines = self.gw.watch()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"inbox: 1 of 1 waiting more than 15 min, the oldest 20 min")


OLD_VERSION_WORDS = ("MIGRATED", "legacy", "older code", "old log", "older version", "old version", "stored before", "saved before", "_already_there", "frozen", "rule_changed", "kept_scan")
OLD_SHAPE_WORDS = ("order_ref", "signed_by", "from_state", "to_state")      # the old envelope and its columns: not in the new path (db.py still serves the old door until P2)


class D9Legacy(Case):
    """The ledger is rebuilt (design, "Migration"): the store P1 owns reads one log version only. The old door (ledger.py, envelope.py, replay.py) and the 8-gate machine go with P2,
    the lint's old hash with P4, the importer's MIGRATED with P11 (plan; Wanda WO-M24422 26-11 23:50); they are not in this list."""
    # db.py is not in the list: its reader of a file from before the migrations table is held by four older test files of the old door (they failed without it, 27-11 00:00); it goes with them in P2.
    OWNED = ("bifrost/dume.py", "bifrost/roles.py", "migrations/0008_ledger_gateway.sql")
    NEW_PATH = ("bifrost/dume.py", "migrations/0008_ledger_gateway.sql")

    def test_legacy_no_reference_to_an_old_log_version_is_left_in_the_store(self):
        hits = []
        for rel in self.OWNED:
            p = ENGINE / rel
            self.assertTrue(p.is_file(), f"{rel} is not there")
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                hits += [f"{rel}:{n}: {w}" for w in OLD_VERSION_WORDS + (OLD_SHAPE_WORDS if rel in self.NEW_PATH else ()) if w.lower() in line.lower()]
        self.assertEqual(hits, [])

    def test_legacy_an_envelope_of_the_old_shape_is_refused_not_read(self):
        old = {"ticket": "1712", "event": {"kind": "CREATED", "hash": "v1", "points": []}, "signed_by": "Head", "order_ref": "o-1", "ts": T0}
        got = self.gw.append(old)
        self.assertEqual(got["status"], "rejected", got)
        self.assertEqual(self.n("event_log"), 0)
        self.assertEqual(self.n("rejected"), 1)

    def test_legacy_the_ledger_tables_hold_no_column_of_the_old_log(self):
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        cols = {r[1] for t in ("event_log", "ticket_state", "inbox") for r in con.execute(f"PRAGMA table_info({t})")}
        self.assertEqual(cols & {"order_ref", "signed_by", "rulesets", "from_state", "to_state", "partial", "part_x", "part_y", "points_version", "merged_in_pr"}, set())


class N10EnvelopeFields(Case):
    def test_every_event_carries_the_fields_of_the_design(self):
        self.gw.append(env())
        got = self.gw.append(env(seq=2, kind="QA_CHECK_RESULT", source="github", sid="check-run-991", stage=3, head="c" * 40, actor="octo-login", role="CI",
                                 result="pass", evidence="https://example.invalid/runs/991", run_id="991", finished_ts=T0 - 30))
        self.assertEqual(got["status"], "accepted", got)
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        self.addCleanup(con.close)
        r = dict(con.execute("SELECT * FROM event_log WHERE seq = 2").fetchone())
        want = {"ticket": "1712", "seq": 2, "event_id": "github:check-run-991", "source": "github", "source_id": "check-run-991", "kind": "QA_CHECK_RESULT", "stage": 3, "head": "c" * 40,
                "actor": "octo-login", "role": "CI", "ts": T0, "result": "pass", "evidence": "https://example.invalid/runs/991", "outside_pipeline": 0, "run_id": "991", "finished_ts": T0 - 30, "writer": "Dum-E"}
        self.assertEqual({k: r[k] for k in want}, want)
        self.assertEqual(r["time_dubai"], "2026-11-18 15:06:40 +04:00")                      # the time is Dubai time, made from ts, never typed

    def test_a_bad_envelope_is_refused_and_listed_each_for_its_own_reason(self):
        self.gw.append(env())
        bad = {"no ticket": {"ticket": ""}, "no source": {"source": None}, "no source id": {"source_id": " "}, "event without a kind": {"event": {}}, "seq 0": {"seq": 0}, "seq as text": {"seq": "2"},
               "a result outside the list": {"result": "no change"}, "an actor that is no text": {"actor": 7}, "a role that is a name": {"role": "Alan Mahon"}, "a stage outside 0 to 7": {"stage": 8},
               "a head that is no sha": {"head": "main"}, "ts as a float": {"ts": 1.5}, "a flag that is no boolean": {"outside_pipeline": "yes"}}
        for name, change in bad.items():
            with self.subTest(name):
                before = self.n("rejected")
                got = self.gw.append(env(**{"seq": 2, "sid": f"bad-{name}", **change}))
                self.assertEqual(got["status"], "rejected", got)
                self.assertEqual(self.n("rejected"), before + 1)
        self.assertEqual(self.n("event_log"), 1)

    def test_result_takes_the_three_words_of_the_design(self):
        for i, word in enumerate(("pass", "fail", "not checked", None), 1):
            self.assertEqual(self.gw.append(env(seq=i, sid=f"r{i}", kind="TICKET_CREATED" if i == 1 else "QA_CHECK_RESULT", result=word))["status"], "accepted", word)


class N11OutsidePipeline(Case):
    def test_a_github_fact_from_the_inbox_is_always_recorded_and_flagged(self):
        self.gw.append(env())
        fact = env(kind="MERGED", source="github", sid="pr-2100-merged", stage=5, actor="some-human", role="GitHub", outside_pipeline=True, head="d" * 40)
        del fact["seq"]                                                # a fact has no number to be stale against
        self.assertEqual(self.gw.take_in(fact, T0), "queued")
        self.assertEqual(self.gw.take_in(fact, T0 + 1), "duplicate")   # seen twice (when it happened, and the hourly catch-up): nothing changes
        self.assertEqual(self.n("inbox"), 1)
        self.assertEqual(self.gw.replay()["applied"], 1)
        st = self.gw.state("1712")
        self.assertEqual((st["seq"], st["stage"]), (2, 5))
        self.assertEqual(self.n("event_log", "outside_pipeline = 1 AND seq = 2"), 1)

    def test_an_engine_order_in_the_outbox_that_went_stale_is_kept_as_failed_never_lost_or_half_applied(self):
        self.gw.append(env())
        order = env(seq=2, kind="READY_CHECK_PASSED", sid="order-1", stage=1)
        self.assertEqual(self.dume.queue_out(self.path, order, T0), "queued")
        self.gw.append(env(seq=2, kind="READY_CHECK_FAILED", sid="direct-2"))      # the ticket moved before the outbox was drained
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["conflict"]), (0, 1), res)
        self.assertEqual(self.n("outbox", "status = 'failed'"), 1)
        self.assertEqual(self.n("event_log"), 2)
        self.assertEqual(self.gw.state("1712")["stage"], 0)


class N12BackupAndChecksum(Case):
    def test_every_write_is_in_the_backup_with_a_checksum_that_chains(self):
        for i in range(1, 4):
            self.gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "HOLD_SET"))
        lines = [json.loads(x) for x in Path(self.path + ".backup.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["event"]["seq"] for x in lines], [1, 2, 3])
        prev = ""
        for x in lines:
            body = json.dumps(x["event"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            self.assertEqual(x["sha256"], hashlib.sha256((prev + body).encode("utf-8")).hexdigest())
            prev = x["sha256"]
        self.assertEqual(self.gw.checksum(), prev)
        self.assertEqual(self.gw.verify_backup(), [])

    def test_a_backup_that_differs_from_the_ledger_is_reported(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        p = Path(self.path + ".backup.jsonl")
        p.write_text(p.read_text(encoding="utf-8").replace("HOLD_SET", "HOLD_SEX"), encoding="utf-8")
        found = self.gw.verify_backup()
        self.assertEqual(len(found), 1, found)
        self.assertIn("line 2", found[0])

    def test_the_ledger_can_be_made_again_from_the_backup_alone(self):
        for i in range(1, 6):
            self.gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "QA_CHECK_RESULT", stage=min(i, 4)))
        want = self.gw.state("1712")
        self.gw.close()
        new = os.path.join(self.dir.name, "restored.db")
        self.assertEqual(self.dume.restore(self.path + ".backup.jsonl", new), 5)
        gw = self.dume.Gateway(new, now=lambda: T0)
        self.addCleanup(gw.close)
        self.assertEqual(gw.state("1712"), want)
        self.assertEqual(gw.checksum(), json.loads(Path(self.path + ".backup.jsonl").read_text(encoding="utf-8").splitlines()[-1])["sha256"])


class N13HourlySelfCheck(Case):
    def test_the_self_check_is_clean_on_a_ledger_nobody_touched_and_writes_nothing(self):
        for i in range(1, 4):
            self.gw.append(env(seq=i, kind="TICKET_CREATED" if i == 1 else "HOLD_SET"))
        before = self.counts()
        self.assertEqual(self.gw.self_check(), [])
        self.assertEqual(self.counts(), before)

    def test_a_ticket_row_with_no_events_and_events_with_no_row_are_both_found(self):
        self.gw.append(env())
        self.gw.append(env(ticket="1713"))
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        con.execute("DELETE FROM ticket_state WHERE ticket = '1713'")
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, work_state, state, since) VALUES ('9999', 1, 0, 'active', '{}', 1)")
        con.commit()
        found = self.gw.self_check()
        self.assertEqual(len(found), 2, found)
        self.assertTrue(any("1713" in x for x in found) and any("9999" in x for x in found), found)


class N14WorkState(Case):
    def test_the_work_state_beside_the_stage_follows_hold_and_escalation_events(self):
        self.gw.append(env(stage=2))
        self.assertEqual(self.gw.state("1712")["work_state"], "active")
        self.gw.append(env(seq=2, kind="HOLD_SET", stage=2, event={"kind": "HOLD_SET", "actor": "wanda", "reason": "waiting for a decision"}))
        st = self.gw.state("1712")
        self.assertEqual((st["stage"], st["work_state"]), (2, "hold"))
        self.gw.append(env(seq=3, kind="HOLD_RELEASED", stage=2))
        self.assertEqual(self.gw.state("1712")["work_state"], "active")
        self.gw.append(env(seq=4, kind="ESCALATED", stage=2, event={"kind": "ESCALATED", "to": ["Jarvis", "Wanda"]}))
        self.assertEqual(self.gw.state("1712")["work_state"], "escalated")

    def test_an_event_with_no_stage_keeps_the_stage_the_ticket_has(self):
        self.gw.append(env(stage=3))
        e = env(seq=2, kind="HOURLY_TICK")
        del e["stage"]
        self.assertEqual(self.gw.append(e)["status"], "accepted")
        self.assertEqual(self.gw.state("1712")["stage"], 3)


class N16ReviewFindings(Case):
    """One test per finding of the code review of head f8067be (27-11 00:10): nothing queued is lost, nothing raises where an answer is due."""

    def fact(self, sid="g1", **kw):
        e = env(sid=sid, source="github", role="GitHub", **kw)
        del e["seq"]
        return e

    def test_a_replay_by_a_writer_that_is_not_dume_touches_no_queue_item(self):
        self.gw.append(env())
        self.gw.take_in(self.fact(), T0)
        order = env(sid="o1")
        del order["seq"]
        self.dume.queue_out(self.path, order, T0)
        res = self.open(writer="Wanda").replay()
        self.assertEqual((res["applied"], res["rejected"], res["conflict"]), (0, 0, 0), res)
        self.assertIn("IR-2", res["refused"])
        self.assertEqual((self.n("inbox", "status = 'pending'"), self.n("outbox", "status = 'pending'")), (1, 1))
        self.assertEqual(self.gw.replay()["applied"], 2)

    def test_a_poison_item_is_listed_and_the_queue_behind_it_moves(self):
        def decide(state, e):
            if e["source_id"] == "bad":
                raise KeyError("x")
            return self.dume.fold(state, e)
        gw = self.open(decide=decide)
        for sid in ("bad", "good"):
            gw.take_in(self.fact(sid), T0)
        res = gw.replay()
        self.assertEqual((res["applied"], res["rejected"]), (1, 1), res)
        self.assertEqual(self.n("inbox", "status = 'rejected'"), 1)
        self.assertEqual(self.n("rejected", "reason LIKE '%KeyError%'"), 1)
        self.assertEqual(gw.replay(), {"applied": 0, "duplicate": 0, "rejected": 0, "conflict": 0, "waiting": 0})
        got = gw.append(env(seq=2, sid="bad"))                         # the same for a direct append: an answer, not an exception
        self.assertEqual(got["status"], "rejected", got)
        self.assertFalse(gw.con.in_transaction)

    def test_a_database_error_in_a_replay_leaves_the_item_pending_and_the_next_replay_applies_it(self):
        """The reader's finding 2 (27-11 00:09): disk full or busy is not the item's fault; it is not rejected, it waits."""
        hit = []

        class Once(self.dume.Gateway):
            def _between(self, env):
                if not hit:
                    hit.append(1)
                    raise sqlite3.OperationalError("database or disk is full")
        gw = Once(self.path, now=lambda: T0)
        self.addCleanup(gw.close)
        gw.take_in(self.fact(), T0)
        with self.assertRaises(sqlite3.OperationalError):
            gw.replay()
        self.assertFalse(gw.con.in_transaction)
        self.assertEqual((self.n("inbox", "status = 'pending'"), self.n("event_log"), self.n("rejected")), (1, 0, 0))
        self.assertEqual(gw.replay()["applied"], 1)

    def test_a_decided_state_the_table_refuses_is_an_answer_and_a_row_in_rejected(self):
        gw = self.open(decide=lambda state, e: dict(self.dume.fold(state, e), stage=9))
        got = gw.append(env())
        self.assertEqual(got["status"], "rejected", got)
        self.assertEqual((self.n("event_log"), self.n("rejected")), (0, 1))

    def test_a_number_json_cannot_hold_is_refused_not_raised(self):
        for value in (float("nan"), float("inf")):
            got = self.gw.append(env(event={"kind": "X", "v": value}))
            self.assertEqual(got["status"], "rejected", got)
            self.assertEqual(self.gw.take_in(self.fact(event={"kind": "X", "v": value}), T0), "rejected")
        self.assertEqual((self.n("event_log"), self.n("inbox"), self.n("rejected")), (0, 0, 4))

    def test_an_order_that_went_stale_in_the_outbox_is_listed_in_rejected(self):
        self.gw.append(env())
        self.dume.queue_out(self.path, env(seq=2, sid="order", kind="READY_CHECK_PASSED", stage=1), T0)
        self.gw.take_in(self.fact(), T0)                               # a fact for the same ticket: it takes number 2 first
        res = self.gw.replay()
        self.assertEqual((res["applied"], res["conflict"]), (1, 1), res)
        self.assertEqual(self.n("outbox", "status = 'failed'"), 1)
        self.assertEqual(self.n("rejected", "reason LIKE '%engine:order%' AND reason LIKE '%not the next one%'"), 1)

    def test_a_queued_event_id_with_other_content_is_refused_and_listed(self):
        self.assertEqual(self.gw.take_in(self.fact(evidence="n=1"), T0), "queued")
        self.assertEqual(self.gw.take_in(self.fact(evidence="n=1"), T0 + 5), "duplicate")
        self.assertEqual(self.gw.take_in(self.fact(evidence="n=2"), T0 + 6), "rejected")
        order = env(sid="o1")
        del order["seq"]
        self.assertEqual(self.dume.queue_out(self.path, order, T0), "queued")
        self.assertEqual(self.dume.queue_out(self.path, dict(order, evidence="other"), T0), "rejected")
        self.assertEqual((self.n("inbox"), self.n("outbox"), self.n("rejected", "reason LIKE '%other content%'")), (1, 1, 2))

    def test_a_github_fact_dated_ahead_waits_in_the_inbox_and_is_recorded_when_its_time_has_come(self):
        clock = [T0]
        gw = self.open(now=lambda: clock[0])
        gw.take_in(self.fact("ahead", ts=T0 + 700), T0)                # the sender's clock runs ahead
        gw.take_in(self.fact("now"), T0)
        res = gw.replay()
        self.assertEqual((res["applied"], res["rejected"], res["waiting"]), (1, 0, 1), res)
        self.assertEqual(self.n("inbox", "status = 'pending'"), 1)
        clock[0] = T0 + 200
        self.assertEqual(gw.replay()["applied"], 1)                    # a fact is always recorded, never refused
        self.assertEqual(self.n("rejected"), 0)

    def test_a_torn_last_line_of_the_backup_is_cut_off_and_written_again(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, kind="HOLD_SET"))
        self.gw.close()
        p = Path(self.path + ".backup.jsonl")
        whole = p.read_text(encoding="utf-8")
        for name, text in (("half a line", whole[:-40]), ("only the newline lost", whole[:-1]), ("rubbish after the last line", whole + '{"event": {"id"')):
            with self.subTest(name):
                p.write_text(text, encoding="utf-8")
                gw = self.open()
                self.assertEqual(gw.verify_backup(), [])
                self.assertEqual(p.read_text(encoding="utf-8"), whole)
                gw.close()
        p.write_text(whole[:-40], encoding="utf-8")
        new = os.path.join(self.dir.name, "r.db")
        self.assertEqual(self.dume.restore(str(p), new), 1)            # the whole events of a torn backup can still be restored

    def test_a_backup_that_cannot_be_written_does_not_turn_a_written_event_into_an_error(self):
        self.gw.append(env())
        p = Path(self.path + ".backup.jsonl")
        p.write_text("not json at all\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
        got = self.gw.append(env(seq=2, kind="HOLD_SET"))
        self.assertEqual(got["status"], "accepted", got)
        self.assertIn("line 1", got["backup_error"])
        self.assertEqual(self.n("event_log"), 2)
        self.assertEqual(len(self.alerts), 1)
        self.assertIn("backup", self.alerts[0])
        self.assertTrue(self.alerts[0].startswith("Dum-E backup alert for the head: the backup "), self.alerts[0])

    def test_an_alert_that_could_not_be_sent_is_sent_at_the_next_watch(self):
        sent = []

        def alert(line):
            if not sent:
                sent.append("failed")
                raise OSError("net")
            sent.append(line)
        gw = self.open(alert=alert)
        e = env(sid="late")
        del e["seq"]
        self.dume.queue_out(self.path, e, T0 - 20 * MIN)
        with self.assertRaises(OSError):
            gw.watch()
        self.assertFalse(gw.con.in_transaction)
        self.assertEqual(len(gw.watch()), 1)
        self.assertEqual(len(sent), 2)
        self.assertEqual(gw.watch(), [])

    def test_the_self_check_reads_the_table_and_the_events_in_one_snapshot(self):
        self.gw.append(env())
        other = self.open()
        real = self.gw._recomputed

        def with_a_write_in_between():
            other.append(env(seq=2, kind="HOLD_SET"))                  # Dum-E writes while the check runs
            return real()
        self.gw._recomputed = with_a_write_in_between
        self.assertEqual(self.gw.self_check(), [])
        self.assertEqual(self.n("event_log"), 2)

    def test_stale_of_eight_appends_racing_for_one_number_exactly_one_lands(self):
        import threading
        self.gw.append(env())
        start, got = threading.Barrier(8), []

        def one(i):
            gw = self.dume.Gateway(self.path, now=lambda: T0)
            try:
                start.wait()
                got.append(gw.append(env(seq=2, sid=f"race-{i}"))["status"])
            finally:
                gw.close()
        threads = [threading.Thread(target=one, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(got), ["accepted"] + ["conflict"] * 7)
        self.assertEqual(self.n("event_log"), 2)
        self.assertEqual(self.gw.verify_backup(), [])


class N15Commands(Case):
    """The entry points the tower's hourly job and the watcher call: python3 -m bifrost.dume <ledger file> <command>. Exit 0 = clean, 1 = something to tell (each line printed), 2 = it could not run."""

    def run_cmd(self, *args):
        r = subprocess.run([sys.executable, "-m", "bifrost.dume", *args], cwd=str(ENGINE), capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.splitlines(), r.stderr

    def test_selfcheck_is_exit_0_when_clean_and_exit_1_with_the_lines_when_not(self):
        self.gw.append(env(stage=2))
        self.gw.close()
        self.assertEqual(self.run_cmd(self.path, "selfcheck")[:2], (0, ["self-check: 1 event(s), 1 ticket(s), 1 state row(s), schema 0008_ledger_gateway.sql (8 migration(s))"]))
        con = sqlite3.connect(self.path)
        con.execute("UPDATE ticket_state SET stage = 5")
        con.commit()
        con.close()
        code, out, _ = self.run_cmd(self.path, "selfcheck")
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1, out)
        self.assertIn("ticket 1712: stage live 5 != recomputed 2", out[0])

    def test_verify_backup_and_checksum(self):
        self.gw.append(env())
        want = self.gw.checksum()
        self.gw.close()
        self.assertEqual(self.run_cmd(self.path, "verify-backup")[:2], (0, [f"backup: 1 event(s), checksum {want}, the same as the ledger"]))
        os.remove(self.path + ".backup.jsonl")
        Path(self.path + ".backup.jsonl").write_text("", encoding="utf-8")
        con = sqlite3.connect(self.path)                               # the backup falls behind only when somebody removes it: the command says so, it does not write it again
        con.close()
        code, out, _ = self.run_cmd(self.path, "verify-backup", "--no-catch-up")
        self.assertEqual((code, out), (1, ["the ledger holds 1 event(s), the backup 0"]))

    def test_watch_prints_the_alert_line_once(self):
        e = env(sid="late")
        del e["seq"]
        self.dume.queue_out(self.path, e, int(__import__("time").time()) - 20 * MIN)
        self.gw.close()
        code, out, _ = self.run_cmd(self.path, "watch")
        self.assertEqual(code, 1)
        self.assertEqual(len(out), 1, out)
        self.assertRegex(out[0], r"outbox: 1 of 1 waiting more than 15 min, the oldest 20 min")
        self.assertEqual(self.run_cmd(self.path, "watch")[:2], (0, []))

    def test_replay_prints_its_counts(self):
        e = env(sid="q1", ts=int(__import__("time").time()) - 5)
        del e["seq"]
        self.dume.queue_out(self.path, e, e["ts"])
        self.gw.close()
        self.assertEqual(self.run_cmd(self.path, "replay")[:2], (0, ["replay: applied 1, duplicate 0, rejected 0, conflict 0"]))
        self.assertEqual(self.n("event_log"), 1)

    def test_a_file_that_is_not_there_or_a_command_that_is_not_one_is_exit_2_and_makes_no_file(self):
        missing = os.path.join(self.dir.name, "nothing.db")
        code, out, err = self.run_cmd(missing, "selfcheck")
        self.assertEqual((code, out), (2, []))
        self.assertIn("is not there", err)
        self.assertFalse(os.path.exists(missing))
        self.assertEqual(self.run_cmd(self.path, "delete-everything")[0], 2)


if __name__ == "__main__":
    unittest.main()
