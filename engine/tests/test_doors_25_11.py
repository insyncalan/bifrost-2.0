"""Seven claims about the doors (25-11 04:13 order), each reproduced first: the log that INSERT OR REPLACE could overwrite by its order, text cut through a character, a bad look that ended the sweep, a fresh
worker on other gate files, a fixed "2 returns", a second late event that replaced the first, and paging from the end. LIMITS: whoever may drop a trigger or an index can still do it (as 1.4 says); the text of
an event is checked to be storable, not to be sensible; the clocks of the scheduler (file_timers, file_stage_hours) are read from the files at each sweep, not from the engine."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, envelope, ledger, readapi, scheduler  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

H = 3600
FACE = "\U0001f600"                                                            # one character, two UTF-16 units
LONE = "\ud83d"
ZERO = {"branch_exists": False, "commits_since_last": 0, "lines_added": 0, "lines_removed": 0, "pr_number": None, "tests_run": 0, "branch_ts": None}


def put(con, t, ticket, e=XE):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, e)
        assert r["status"] == "accepted", r
    return con


def ctx(con, ticket):
    return view(ledger.load_state(con, ticket))


def env(ev, by="Head", order="x1", ticket="1500", ts=1_700_500_000):
    return {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": order, "ts": ts}


def files(**change):
    """A copy of the gate files in a folder of its own, with gate=function(body) applied."""
    d = tempfile.mkdtemp()
    for f in (ROOT / "rulesets").glob("*.json"):
        shutil.copy(f, d)
    edit(d, **change)
    return d


def edit(d, **change):
    for gate, fn in change.items():
        p = Path(d) / f"{gate}.json"
        body = json.loads(p.read_text())
        fn(body)
        p.write_text(json.dumps(body))


class TheLogIsNeverOverwritten(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for n, t in enumerate(("T1", "T1", "T2"), 1):
            db.append_event(self.con, t, {"kind": "X", "n": n}, "Head", f"O{n}", n)
        for n in (1, 2):
            self.con.execute("INSERT INTO rejected (ts, ticket, reason, payload) VALUES (?,?,?,?)", (n, "T1", f"r{n}", "{}"))

    def all(self):
        return [[tuple(r) for r in self.con.execute(f"SELECT * FROM {t}")] for t in ("events ORDER BY seq", "rejected ORDER BY id")]

    def refused(self, sql):
        before = self.all()
        with self.assertRaises(sqlite3.IntegrityError, msg=sql) as cm:
            self.con.execute(sql)
        self.assertEqual(self.all(), before, sql)
        return str(cm.exception)

    def test_replace_by_the_order_of_an_event_is_refused(self):
        for verb in ("INSERT OR REPLACE", "REPLACE"):
            for cols, vals in (("", ""), ("seq, ", "77, "), ("seq, ", "NULL, "), ("seq, ", "-1, "), ("seq, ", "2, "), ("rowid, ", "78, ")):
                for flag in ("OFF", "ON"):
                    self.con.execute(f"PRAGMA recursive_triggers = {flag}")
                    self.refused(f"{verb} INTO events ({cols}ticket, event, signed_by, order_ref, ts) VALUES ({vals}'T1', '{{}}', 'Human', 'O1', 9)")
        self.con.execute("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version) VALUES ('T9','{}',0,'{}',0,0)")
        self.refused("INSERT OR REPLACE INTO events (ticket, event, signed_by, order_ref, ts) SELECT ticket, '{}', 'Human', order_ref, 9 FROM events")

    def test_replace_by_the_seq_and_update_or_replace_are_refused(self):
        self.refused("INSERT OR REPLACE INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES (2, 'T1', '{}', 'Human', 'new', 9)")
        self.refused("INSERT OR REPLACE INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES ('2', 'T1', '{}', 'Human', 'new', 9)")
        self.refused("UPDATE OR REPLACE events SET order_ref = 'O1' WHERE seq = 2")
        self.refused("UPDATE OR REPLACE events SET seq = 1 WHERE seq = 2")
        self.refused("UPDATE OR REPLACE rejected SET id = 1 WHERE id = 2")

    def test_replace_of_a_rejected_row_by_its_id_is_refused(self):
        for verb in ("INSERT OR REPLACE", "REPLACE", "INSERT"):
            for key, val in (("id", "1"), ("id", "'1'"), ("rowid", "2"), ("id", "1.0")):
                self.refused(f"{verb} INTO rejected ({key}, ts, reason, payload) VALUES ({val}, 9, 'gone', '{{}}')")

    def test_a_row_with_an_id_below_one_cannot_stand_in_the_way_of_the_next_one(self):      # a BEFORE INSERT trigger sees -1 for an id the database is to choose
        for verb in ("INSERT", "INSERT OR REPLACE"):
            for n in (-1, 0):
                self.refused(f"{verb} INTO rejected (id, ts, reason, payload) VALUES ({n}, 9, 'x', '{{}}')")
                self.refused(f"{verb} INTO events (seq, ticket, event, signed_by, order_ref, ts) VALUES ({n}, 'T1', '{{}}', 'Human', 'new', 9)")
        db.append_event(self.con, "T3", {"kind": "X"}, "Head", "O1", 9)

    def test_new_rows_still_go_in_and_the_same_order_on_another_ticket_is_another_event(self):
        db.append_event(self.con, "T3", {"kind": "X"}, "Head", "O1", 9)
        db.append_event(self.con, "T1", {"kind": "X"}, "Head", "O9", 9)
        self.con.execute("INSERT INTO rejected (ts, reason, payload) VALUES (9,'r','{}')")
        self.con.execute("INSERT INTO rejected (id, ts, reason, payload) VALUES (50, 9,'r','{}')")
        self.assertEqual([len(x) for x in self.all()], [5, 4])

    def test_a_saved_file_of_the_first_five_migrations_is_upgraded_with_its_rows(self):
        for listed in (False, True):
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d, True)
            f = os.path.join(d, "old.db")
            con = db.connect(f)
            names = [m for m in sorted(db.MIGRATIONS.glob("*.sql")) if m.name < "0006"]
            self.assertEqual(len(names), 5)
            for m in names:
                con.executescript(m.read_text())
            if listed:
                con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")
                con.executemany("INSERT INTO schema_migrations VALUES (?)", [(m.name,) for m in names])
            db.append_event(con, "T1", {"kind": "X"}, "Head", "O1", 1)
            con.execute("INSERT INTO rejected (ts, reason, payload) VALUES (1,'r','{}')")
            con.close()
            for _ in range(2):
                self.con = db.migrate(db.connect(f))
                self.assertEqual([len(x) for x in self.all()], [1, 1])
                self.refused("REPLACE INTO events (ticket, event, signed_by, order_ref, ts) VALUES ('T1', '{}', 'Human', 'O1', 9)")
                self.refused("REPLACE INTO rejected (id, ts, reason, payload) VALUES (1, 9, 'gone', '{}')")
                self.con.close()

    def test_a_retry_through_the_ledger_is_still_a_duplicate(self):
        e = env({"kind": "CREATED", "hash": "v1", "points": ["AP1"]})
        self.assertEqual([ledger.submit(self.con, e, XE)["status"] for _ in range(2)], ["accepted", "duplicate"])


class TextIsCutByCharacters(unittest.TestCase):
    LONG = "a" * 499 + FACE + "b" * 20                                           # unit 500 is the middle of the face
    KEPT = "a" * 499 + FACE

    def setUp(self):
        self.con = db.migrate(db.connect())

    def accept(self, t, by, ev):
        put(self.con, t, "1500")
        r = ledger.submit(self.con, env(ev, by, ts=t.ts + 60), XE)
        self.assertEqual(r["status"], "accepted", r)
        return ctx(self.con, "1500")

    def test_size_reason(self):
        self.assertEqual(self.accept(XT(3), "FDE", {"kind": "SIZE_REASON", "reason": " " + self.LONG})["size_reason"], self.KEPT)

    def test_build_log_reason(self):
        self.assertEqual(self.accept(XT(2), "CI", {"kind": "BUILD_LOG", "taken": False, "reason": " " + self.LONG})["build_logs"][0]["reason"], self.KEPT)

    def test_stage_return_reason(self):
        t = XT(2)
        for h in (2, 5):
            t.ts = t.s["stage_since"] + h * H - 60
            t.do("CI", dict(ZERO, kind="BUILD_LOG"))
        t.ts = t.s["stage_since"] + 6 * H
        self.assertEqual(self.accept(t, "Scheduler", {"kind": "STAGE_RETURN", "reason": " " + self.LONG})["stage_return"]["reason"], self.KEPT)

    def test_loop_resolved_reason_of_a_loop_and_of_the_second_return(self):
        t = XT(6)
        for _ in range(2):
            t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertEqual(self.accept(t, "Head", {"kind": "LOOP_RESOLVED", "stage": 5, "reason": " " + self.LONG})["loops"]["5"]["resolved"][0]["reason"], self.KEPT)
        t = returned(XT(6), 2)
        self.con = db.migrate(db.connect())
        self.assertEqual(self.accept(t, "Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": " " + self.LONG})["flags"]["returns_resolved"][0]["reason"], self.KEPT)

    def test_the_first_eight_of_a_head_are_eight_characters_all_the_way(self):
        head = "a" * 7 + FACE + "b" * 32
        t = XT(8, head=head)
        self.assertEqual((t.s["read"]["head8"], t.s["done"]["head8"], t.stage), ("a" * 7 + FACE, "a" * 7 + FACE, 7))
        put(self.con, t, "1500")
        for step, by, ev in ((6, "Head", {"kind": "MERGED", "head": "c" * 7 + FACE, "merge_sha": "m"}), (7, "Product Manager", {"kind": "DONE_CHECK", "head8": "c" * 8}),
                             (5, "FDE", {"kind": "READ_APPROVE", "head": "c" * 7 + FACE, "actor": "r-2", "points": POINTS})):
            con = put(db.migrate(db.connect()), XT(step, head=head), "1500")
            r = ledger.submit(con, env(ev, by), XE)
            self.assertEqual(r["status"], "rejected", ev)
            self.assertTrue(ev["kind"] == "DONE_CHECK" or FACE in r["reason"], (ev, r))
        t = XT(6, head=head)
        n = "d" * 7 + FACE + "d"
        t.do("CI", {"kind": "NEW_COMMIT", "head": n, "pure_merge_of_main": True})
        self.assertEqual((t.s["read"]["head8"], t.s["read"]["carried_from"], t.stage), ("d" * 7 + FACE, "a" * 7 + FACE, 5))
        t.do("FDE", {"kind": "READ_CHANGES", "head": n, "actor": "r-3", "points": POINTS})
        self.assertEqual(t.s["read"]["head8"], "d" * 7 + FACE)
        t = XT(3, head=head)
        t._st = json.loads(json.dumps(t._st).replace('"ci_scan": {"head": "a', '"ci_scan": {"head": "z'))
        t.do("FDE", {"kind": "HEADER_EDITED"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (2, f"ci_scan not recorded on head {'a' * 7}{FACE}"))

    def test_what_a_refusal_and_a_wait_say_of_a_head(self):
        mine, other = "a" * 7 + FACE, "a" * 7 + "\U0001f601"                       # the same first unit of the eighth character: two heads all the same
        merge = XT(6, head=mine + "b")
        self.assertEqual(merge.refused("Head", {"kind": "MERGED", "head": other + "b", "merge_sha": "m"}), f"merge of {other} but the PR head is {mine} (merge with the exact head)")
        self.assertEqual(merge.refused("FDE", {"kind": "READ_APPROVE", "head": other + "b", "actor": "r-2", "points": POINTS}), f"read for {other} but the PR head is {mine}")
        merge._st = json.loads(json.dumps(merge._st).replace(json.dumps({"head8": mine})[1:-1], json.dumps({"head8": other})[1:-1]))
        merge.do("FDE", {"kind": "HEADER_EDITED"})
        self.assertEqual((merge.stage, merge.s["blocked_by"]), (4, f"the read is for {other}, the head is {mine}"))
        d = files(DONE=lambda b: b.update(entry_refusals=[x for x in b["entry_refusals"] if x["event"] != "DONE_CHECK_NAMES_OTHER_HEAD"]))
        self.addCleanup(shutil.rmtree, d, True)
        e = XEngine(d)
        self.addCleanup(e.close)
        self.assertEqual(XT(7, engine=e, head=mine + "b").refused("Product Manager", {"kind": "DONE_CHECK", "head8": other}), f"the done-check is for {other}, the merged head is {mine}")

    def test_a_text_is_cut_only_when_it_is_too_long(self):
        for text, kept in ((FACE * 500, FACE * 500), (FACE * 501, FACE * 500), ("a" * 500, "a" * 500), ("a" * 501, "a" * 500), ("  x ", "x")):
            t = XT(3)
            t.do("FDE", {"kind": "SIZE_REASON", "reason": text})
            self.assertEqual(t.s["size_reason"], kept)


class TheCliComparesAsTheMachineCuts(unittest.TestCase):
    REASONS = ("a" * 499 + FACE + "b", FACE * 600, "﻿x﻿", "x\x85", "x\x1f", "\x1cx", " x　", " a" + " " * 600 + "b", "x​", "᠎x")

    def run_(self, con, reason, now):
        out = []
        code = cli.main(["sizereason", "1500", "--reason", reason, "--by", "w", "--apply"], con=con, engine=XE, out=out.append, now=now)
        return code, out[0]

    def test_the_same_command_again_is_already_applied_whatever_the_text(self):
        for n, reason in enumerate(self.REASONS):
            con = put(db.migrate(db.connect()), XT(3), "1500")
            self.assertEqual(self.run_(con, reason, 1_700_100_000)[0], 0, n)
            code, out = self.run_(con, reason, 1_700_100_100)
            self.assertEqual((code, "already applied" in out), (0, True), (n, out))
            self.assertEqual(con.execute("SELECT count(*) FROM events WHERE order_ref LIKE 'CLI-%'").fetchone()[0], 1, n)
            con.execute("SELECT 1")

    def test_what_the_dry_run_shows_is_what_is_written(self):
        for reason in self.REASONS:
            con = put(db.migrate(db.connect()), XT(3), "1500")
            out = []
            cli.main(["sizereason", "1500", "--reason", reason, "--by", "w"], con=con, engine=XE, out=out.append, now=1_700_100_000)
            self.run_(con, reason, 1_700_100_000)
            self.assertIn("-> %s (by w" % ctx(con, "1500")["size_reason"], out[0])

    def test_text_that_is_no_text_is_refused_in_the_dry_run_too_and_can_be_printed(self):
        for extra in ([], ["--apply"]):
            con = put(db.migrate(db.connect()), XT(3), "1500")
            out = []
            self.assertEqual(cli.main(["sizereason", "1500", "--reason", "x" + LONE, "--by", "w"] + extra, con=con, engine=XE, out=out.append, now=1_700_100_000), 1)
            self.assertIn("REFUSED", out[0].encode("utf-8").decode())


class WhatCannotBeStoredIsRejected(unittest.TestCase):
    def setUp(self):
        self.con = put(db.migrate(db.connect()), XT(3), "1500")
        self.n = self.con.execute("SELECT count(*) FROM events").fetchone()[0]

    def rejected(self, e, word, ticket="1500"):
        before = self.con.execute("SELECT count(*) FROM rejected").fetchone()[0]
        for door in (lambda: ledger.submit(self.con, e, XE)["status"], lambda: envelope.submit(self.con, e)[0]):
            self.assertEqual(door(), "rejected", ascii(e))
            before += 1
            rows = self.con.execute("SELECT * FROM rejected ORDER BY id").fetchall()
            self.assertEqual(len(rows), before)
            self.assertIn(word, rows[-1]["reason"])
            self.assertEqual(rows[-1]["ticket"], ticket)
            json.loads(rows[-1]["payload"])
        self.assertEqual(self.con.execute("SELECT count(*) FROM events").fetchone()[0], self.n)

    def test_a_lone_surrogate_anywhere_in_an_event(self):
        for ev in ({"kind": "SIZE_REASON", "reason": "x" + LONE}, {"kind": "SIZE_REASON", "reason": "\ude00"}, {"kind": "ACTIVITY", "what": ["a", {"b": LONE}]}, {"kind": "ACTIVITY", "what": "w", LONE: 1},
                   {"kind": "HEADER" + LONE}, {"kind": "ACTIVITY", "what": "\ude00\ud83d"}, {"kind": "MERGED", "head": LONE, "merge_sha": "m"}):
            self.rejected(env(ev), "cannot be stored")

    def test_a_lone_surrogate_in_the_envelope(self):
        ev = {"kind": "ACTIVITY", "what": "w"}
        self.rejected(env(ev, order="o" + LONE), "order_ref")
        self.rejected(env(ev, ticket="15" + LONE), "ticket", ticket="15\\ud83d")
        self.rejected(env(ev, by="Head" + LONE), "not a role")

    def test_what_is_not_json(self):
        ring = {"kind": "ACTIVITY", "what": "w"}
        ring["ring"] = ring
        for ev in ({"kind": "ACTIVITY", "what": float("nan")}, {"kind": "ACTIVITY", "what": float("inf")}, {"kind": "ACTIVITY", "what": {1, 2}}, {"kind": "ACTIVITY", "what": object()}, {"kind": "ACTIVITY", 1: 2}, ring):
            self.rejected(env(ev), "cannot be stored")

    def test_an_object_whose_own_error_is_no_text(self):
        class Bad(dict):
            def items(self):
                raise ValueError(LONE)
        self.rejected(env({"kind": "ACTIVITY", "what": Bad(a=1)}), "cannot be stored (ValueError: \\ud83d)")

    def test_every_real_character_is_stored_as_it_came(self):
        for n, text in enumerate((FACE, "￿\U0010ffff", "é‮\x01", "\\ud83d")):
            r = ledger.submit(self.con, env({"kind": "SIZE_REASON", "reason": "x" + text + "x"}, "FDE", order=f"t{n}", ts=1_700_500_000 + n), XE)
            self.assertEqual((r["status"], ctx(self.con, "1500")["size_reason"]), ("accepted", "x" + text + "x"))

    def test_a_kept_log_is_not_asked_again_in_a_replay(self):
        self.con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts, rulesets, from_state, to_state) VALUES ('1500', ?, 'FDE', 'old', 1700500000, '{}', 'S2', 'S2')",
                         ('{"kind":"SIZE_REASON","reason":"' + "a" * 600 + '"}',))
        ledger.rebuild(self.con, XE)
        self.assertEqual(ctx(self.con, "1500")["size_reason"], "a" * 500)


class Odd:
    def __str__(self):
        raise ValueError("no text")


class OdLook(dict):
    def keys(self):
        raise RuntimeError("no keys")
    __iter__ = keys


def looks():
    def up(x):
        raise x
    ring = dict(ZERO)
    ring["ring"] = ring
    deep = []
    for _ in range(3000):
        deep = [deep]
    return {"text": "nothing", "list": [ZERO], "pairs": [("taken", True)], "nan": float("nan"), "set": {1}, "true": True, "zero": 0, "empty text": "", "bytes": b"x", "odd": Odd(), "odd keys": OdLook(ZERO),
            "field set": dict(ZERO, tests_run={1}), "field nan": dict(ZERO, tests_run=float("nan")), "field object": dict(ZERO, pr_number=object()), "ring": ring, "deep": dict(ZERO, x=deep),
            "lone": dict(ZERO, note=LONE), "keys": {1: 2, **ZERO}, "reason object": {"taken": False, "reason": {"toString": 1}}, "no reason": {"taken": False},
            "raises odd": lambda: up(Exception(Odd())), "raises lone": lambda: up(OSError("no file x" + LONE)), "raises blank": lambda: up(ValueError())}


class OneBadLook(unittest.TestCase):
    def sweep(self, bad, before=None):
        con = db.migrate(db.connect())
        for t in ("1", "2", "3"):
            put(con, XT(2), t)
        now = XT(2).s["stage_since"] + 2 * H

        def look(t):
            if t != "2":
                return dict(ZERO)
            return bad() if callable(bad) and not isinstance(bad, type) else bad
        res = scheduler.collect_logs(con, now, look, XE)
        return con, res, {t: ctx(con, t)["build_logs"] for t in ("1", "2", "3")}, now

    def test_it_is_not_checked_for_that_ticket_with_a_reason_and_the_others_are_done(self):
        for name, bad in looks().items():
            con, res, logs, now = self.sweep(bad)
            self.assertEqual([[x["text"] for x in logs[t]] for t in "123"], [["No activity"], ["not checked"], ["No activity"]], name)
            self.assertTrue(logs["2"][0]["reason"].startswith("the check "), (name, logs["2"]))
            self.assertEqual((res, logs["2"][0]["taken"]), ({"accepted": 3, "duplicate": 0, "rejected": 0}, False), name)
            self.assertTrue(scheduler.log_due(ctx(con, "2"), now + H, scheduler.file_stage_hours()[2]), "tried again at the next sweep (S7)")

    def test_a_good_look_and_no_look_are_as_before(self):
        for bad, text in ((dict(ZERO, tests_run=2), "activity"), (None, "not checked"), ({"taken": False, "reason": "GitHub is down"}, "not checked")):
            con, res, logs, now = self.sweep(bad)
            self.assertEqual((logs["2"][0]["text"], res["accepted"]), (text, 3))
        self.assertEqual(logs["2"][0]["reason"], "GitHub is down")

    def test_an_engine_that_is_down_is_not_called_a_bad_look(self):
        class Down:
            versions = {}

            def decide(self, *a, **k):
                raise RuntimeError("the xstate worker died")
        con = put(db.migrate(db.connect()), XT(2), "1")
        with self.assertRaises(RuntimeError):
            scheduler.collect_logs(con, ctx(con, "1")["stage_since"] + 2 * H, lambda t: dict(ZERO), Down())
        self.assertEqual(ctx(con, "1")["build_logs"], [])


class OneEngineOneSetOfGateFiles(unittest.TestCase):
    def names(self, e):
        return XT(3, engine=e).s["blocked_by"]

    def kill(self, e):
        e._p.kill()
        e._p.wait()
        with self.assertRaises(RuntimeError):
            e.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, 100)

    def engine(self, d):
        e = XEngine(d)
        self.addCleanup(e.close)
        return e

    @staticmethod
    def other(body):
        body["required_checks"], body["version"] = ["other"], body["version"] + 7

    def test_a_fresh_worker_goes_on_with_the_files_the_engine_started_with(self):
        d = files(PT_MAP_CI=lambda b: b.update(required_checks=["first"]))
        self.addCleanup(shutil.rmtree, d, True)
        e = self.engine(d)
        was = dict(e.versions)
        edit(d, PT_MAP_CI=self.other)
        for _ in range(2):
            self.kill(e)
            self.assertEqual((self.names(e), e.versions), ("first is missing", was))
        self.assertEqual(self.names(self.engine(d)), "other is missing")                  # a new engine reads the files of now

    def test_also_when_the_files_of_now_do_not_build_or_are_gone(self):
        d = files(PT_MAP_CI=lambda b: b.update(required_checks=["first"]))
        self.addCleanup(shutil.rmtree, d, True)
        e = self.engine(d)
        (Path(d) / "PT_MAP_CI.json").write_text("{ half")
        self.kill(e)
        self.assertEqual(self.names(e), "first is missing")
        os.rename(d, d + "-moved")
        self.addCleanup(shutil.rmtree, d + "-moved", True)
        self.kill(e)
        self.assertEqual(self.names(e), "first is missing")

    def test_a_reload_is_the_way_to_the_files_of_now_and_is_kept_as_well(self):
        d = files(PT_MAP_CI=lambda b: b.update(required_checks=["first"]))
        self.addCleanup(shutil.rmtree, d, True)
        e = self.engine(d)
        v = e.versions["PT_MAP_CI"]
        edit(d, PT_MAP_CI=self.other)
        e.reload(d)
        edit(d, PT_MAP_CI=lambda b: b.update(required_checks=["third"], version=b["version"] + 1))
        self.kill(e)
        self.assertEqual((self.names(e), e.versions["PT_MAP_CI"]), ("other is missing", v + 7))

    def test_a_reload_that_failed_changes_nothing(self):
        d = files(PT_MAP_CI=lambda b: b.update(required_checks=["first"]))
        bad = files(PT_MAP_CI=lambda b: b.update(stage_to=9))
        for x in (d, bad):
            self.addCleanup(shutil.rmtree, x, True)
        e = self.engine(d)
        with self.assertRaises(RuntimeError):
            e.reload(bad)
        self.assertEqual(self.names(e), "first is missing")
        self.kill(e)
        self.assertEqual(self.names(e), "first is missing")

    def test_the_default_files_go_through_the_same_way_unchanged(self):
        e = XEngine()
        self.addCleanup(e.close)
        a = XT(8, engine=e)._st
        self.kill(e)
        self.assertEqual(XT(8, engine=e)._st, a)


def returned(t, times):
    """`times` returns from Ready to merge to In reads, each by a new head."""
    for n in range(times):
        h = "def0"[n] * 40
        t.do("CI", {"kind": "NEW_COMMIT", "head": h, "size": 50})
        if n < times - 1:
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": h})
            t.green(h)
            t.do("FDE", {"kind": "READ_APPROVE", "head": h, "actor": f"reader-{n + 2}", "points": list(POINTS)})
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": h})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


class TheReturnsAreCounted(unittest.TestCase):
    def engine(self, cap):
        d = files(MERGE_ARGOS=lambda b: b["loop"].update(cap=cap))
        self.addCleanup(shutil.rmtree, d, True)
        e = XEngine(d)
        self.addCleanup(e.close)
        return e

    def test_the_text_names_the_cap_of_the_rules(self):
        for cap, words in ((1, "after 1 return:"), (2, "after 2 returns:"), (3, "after 3 returns:"), (4, "after 4 returns:")):
            t = returned(XT(6, engine=self.engine(cap)), cap)
            self.assertIn(words, t.s["blocked_by"], cap)
            self.assertEqual(t.stage, 4)

    def test_it_is_the_count_of_then_when_the_cap_changes_later_and_after_the_other_loop_is_resolved(self):
        t = returned(XT(6, engine=self.engine(3)), 3)
        t.E = XE
        del t._st["context"]["flags"]["back_to_4_from_5"]                         # as LOOP_RESOLVED of stage 5 does
        t.do("FDE", {"kind": "HEADER_EDITED"})
        self.assertIn("after 3 returns:", t.s["blocked_by"])

    def test_a_row_stored_before_the_number_was_kept_shows_its_count(self):
        t = returned(XT(6), 2)
        t._st["context"]["flags"]["escalated"].pop("returns", None)
        t.do("FDE", {"kind": "HEADER_EDITED"})
        self.assertIn("after 2 returns:", t.s["blocked_by"])
        self.assertEqual(t.stage, 4)


class EveryLateEventIsKept(unittest.TestCase):
    def shipped(self):
        t = XT(8)
        t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": t.ts})
        return t

    def test_the_text_names_each_and_the_list_has_every_one(self):
        t = self.shipped()
        t.do("CI", {"kind": "PR_REVERTED"})
        one = t.s["late_alarm"]
        self.assertEqual(one["text"], "PR_REVERTED on a closed row (shipped): reopen it or not")
        since = t.ts
        t.do("Head", {"kind": "WRONG_TAG", "name": "v1.3.8"})
        t.do("CI", {"kind": "PR_REVERTED"})
        a = t.s["late_alarm"]
        self.assertEqual(a["text"], "PR_REVERTED (2 times), WRONG_TAG on a closed row (shipped): reopen it or not")
        self.assertEqual([(x["kind"], x["by"], x["ts"]) for x in a["events"]], [("PR_REVERTED", "CI", since), ("WRONG_TAG", "Head", since + 60), ("PR_REVERTED", "CI", since + 120)])
        self.assertEqual((a["to"], a["since"], t.stage, t.s["closed"]["kind"]), ("Head", since, 7, "shipped"))

    def test_an_alarm_stored_before_the_list_was_kept_is_not_lost(self):
        t = self.shipped()
        t.do("CI", {"kind": "PR_REVERTED"})
        t._st["context"]["late_alarm"].pop("events", None)
        was = t.s["late_alarm"]["since"]
        t.do("Head", {"kind": "WRONG_TAG", "name": "v1.3.8"})
        self.assertEqual(t.s["late_alarm"]["text"], "PR_REVERTED, WRONG_TAG on a closed row (shipped): reopen it or not")
        self.assertEqual([x["ts"] for x in t.s["late_alarm"]["events"]], [was, t.ts])

    def test_the_list_shows_it_and_a_reopen_ends_it(self):
        t = self.shipped()
        t.do("CI", {"kind": "PR_REVERTED"})
        t.do("Head", {"kind": "WRONG_TAG", "name": "v1.3.8"})
        con = put(db.migrate(db.connect()), t, "R")
        self.assertIn("PR_REVERTED, WRONG_TAG", readapi.alarms(con)[0]["alarm"]["text"])
        before = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], before)
        t.do("Head", {"kind": "REOPEN"})
        self.assertIsNone(t.s["late_alarm"])


class Paging(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for n in range(3):
            put(self.con, XT(), str(2000 + n))
        ledger.submit(self.con, env({"kind": "NOPE"}, ticket="2000"), XE)

    def test_bad_paging_is_refused_as_other_bad_input_is(self):
        want = readapi.route(self.con, "/api/tickets?stage=x")
        self.assertEqual(want[0], 400)
        for q in ("/api/tickets?offset=-1", "/api/tickets?offset=-3&limit=2", "/api/tickets?limit=0", "/api/tickets?limit=-1", "/api/tickets?offset=x", "/api/tickets?limit=1.5",
                  "/api/rejected?limit=0", "/api/rejected?limit=-5", "/api/history/2000?since=-1", "/api/history/2000?since=" + "9" * 30):
            self.assertEqual(readapi.route(self.con, q), want, q)
        with self.assertRaises(ValueError):
            readapi.tickets(self.con, offset=-1)

    def test_good_paging_is_as_before(self):
        r = lambda q: readapi.route(self.con, "/api/tickets" + q)[1]
        self.assertEqual([x["ticket"] for x in r("?offset=1&limit=1")["tickets"]], ["2001"])
        self.assertEqual((r("?offset=3")["tickets"], r("?offset=3")["total"], r("?limit=100000")["limit"], len(r("")["tickets"])), ([], 3, 500, 3))
        self.assertEqual(readapi.route(self.con, "/api/rejected?limit=1")[0], 200)
        self.assertEqual(len(readapi.route(self.con, "/api/history/2000?since=0")[1]["events"]), 1)


if __name__ == "__main__":
    unittest.main()
