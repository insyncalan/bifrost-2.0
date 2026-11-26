"""25-11, two writers on one ledger (the two-process findings D2 to D5, D7, D8 of j-conc, built again here): a sweep's event says for which stay it was made and is refused at the door for another one; a CLI command
whose row got another event between its read and its write ends with exit 3; a migration file is applied whole or not at all; a worker is never shared over a fork; the read API says why it cannot read; verify compares
in one transaction. LIMIT: the other writer is put in at the named points (a connection that lets it in, a fork, a process that ends in the middle of a statement list), not by chance; no power cut, no network file system."""
import gc
import json
import os
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger, readapi, scheduler  # noqa: E402
from bifrost.common import Rejected  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

H = 3600
EXP = "4000000000"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.f = os.path.join(self.dir, "l.db")

    def open(self, f=None):
        con = db.connect(f or self.f)
        self.addCleanup(con.close)
        return con

    def ledger(self, t=None, row="1500"):
        con = db.migrate(self.open())
        if t is not None:
            self.put(con, t.log, row)
        return con

    def put(self, con, log, row="1500", tag="o"):
        for n, (by, ev, ts) in enumerate(log):
            got = ledger.submit(con, {"ticket": row, "event": ev, "signed_by": by, "order_ref": f"{tag}{n}", "ts": ts}, XE)
            assert got["status"] == "accepted", got

    def send(self, con, by, ev, ref, ts, row="1500"):
        got = ledger.submit(con, {"ticket": row, "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)
        self.assertEqual(got["status"], "accepted", got)

    def ctx(self, con, row="1500"):
        return view(ledger.load_state(con, row))

    def n(self, con, what="events"):
        return con.execute(f"SELECT count(*) FROM {what}").fetchone()[0]


class Between:
    """A connection that calls `fn(sql)` before each statement it runs (the other process gets its turn there)."""

    def __init__(self, con, fn):
        self._con, self._fn = con, fn

    def execute(self, sql, *a):
        self._fn(sql)
        return self._con.execute(sql, *a)

    def __getattr__(self, name):
        return getattr(self._con, name)


# ---- D2: a sweep's event is for one stay -------------------------------------------------------------------------------------------------------------
def moves(frm, to):
    """The events that bring a row of XT(frm) to XT(to)."""
    a, b = XT(frm).log, XT(to).log
    return b[len(a):]


class StaleSweep(Base):
    def stale(self, stage, hours, log, tag="m"):
        """A sweep reads the row at `stage`, then `log` is written by another connection, then the sweep writes. -> (counts, con, now)"""
        con = self.ledger(XT(stage))
        now = self.ctx(con)["stage_since"] + int(hours * H)
        other = self.open()
        got = scheduler.run_once(con, now, XE, lambda: self.put(other, [(b, e, now - 60 + i) for i, (b, e, _) in enumerate(log)], tag=tag))
        self.assertGreater(got["emitted"], 0)
        return got, con, now

    def clock(self, con):
        return [json.loads(r[0])["kind"] for r in con.execute("SELECT event FROM events WHERE signed_by='Scheduler' ORDER BY seq")]

    def test_a_sweeps_event_names_the_stay_and_its_key_and_the_rest_of_it_are_what_they_were(self):
        seen = set()
        cases = [(0, 5), (1, 5), (2, 3), (2, 6.5), (3, 5), (3, 13), (4, 13), (5, 13), (6, 13)]
        for stage, hours in cases:
            s = XT(stage).s
            now = s["stage_since"] + int(hours * H)
            for env in scheduler.due("77", s, now):
                ev = env["event"]
                seen.add(ev["kind"])
                self.assertEqual((ev["since"], ev["stage"]), (s["stage_since"], s["stage"]), ev)
                self.assertTrue(env["order_ref"].startswith(f"SCHED-77-{ev['kind']}-s{s['stage']}-{s['stage_since']}"), env)
                self.assertEqual((env["signed_by"], env["ts"], ev["scheduler"]), ("Scheduler", now, 1))
                self.assertIn("status", XE.decide(XT(stage)._st, "Scheduler", ev, now), ev)          # the row is as the sweep read it: taken
        self.assertTrue({"UNASSIGNED_ALERT", "BALANCE_COUNT", "DEEP_DIVE", "BUILD_NOT_CHECKED", "STUCK_CHECK", "STUCK_ALERT", "STALLED", "CHASE"} <= seen, seen)
        h = scheduler.file_stage_hours()[3][1]
        env = next(e for e in scheduler.due("77", XT(3).s, XT(3).s["stage_since"] + h * H) if e["event"]["kind"] == "STUCK_ALERT")
        self.assertEqual({k: v for k, v in env["event"].items() if k != "since"}, {"kind": "STUCK_ALERT", "scheduler": 1, "level": "alert", "stage": 3, "hours": h, "step": 1})
        env = next(e for e in scheduler.due("77", XT(2).s, XT(2).s["stage_since"] + 3 * H) if e["event"]["kind"] == "DEEP_DIVE")
        self.assertEqual((set(env["event"]), env["order_ref"]), ({"kind", "scheduler", "since", "stage", "hours", "step"}, f"SCHED-77-DEEP_DIVE-s2-{XT(2).s['stage_since']}-step0"))

    def test_a_deep_dive_for_a_build_that_became_a_pr_takes_no_step_of_the_prs_clock(self):
        got, con, now = self.stale(2, 3, moves(2, 3))
        s = self.ctx(con)
        self.assertEqual((s["stage"], got["accepted"], got["rejected"], s["flags"].get("sched_step")), (3, 0, got["emitted"], None))
        why = con.execute("SELECT reason FROM rejected ORDER BY id LIMIT 1").fetchone()[0]
        self.assertTrue(why.startswith("DEEP_DIVE") and str(s["stage_since"]) in why, why)
        sh = scheduler.file_stage_hours()[3]
        got = scheduler.run_once(con, s["stage_since"] + sh[0] * H, XE)                                # the check at the first hour of the new stay is not swallowed
        self.assertEqual((got["rejected"], self.clock(con)), (0, ["STUCK_CHECK"]))

    def test_every_rule_of_the_clock_is_refused_when_the_row_has_moved_on(self):
        h3 = scheduler.file_stage_hours()[3]
        for stage, hours, to, kind in ((0, 5, 1, "UNASSIGNED_ALERT"), (1, 5, 2, "BALANCE_COUNT"), (2, 3, 3, "DEEP_DIVE"), (3, h3[0], 4, "STUCK_CHECK"), (3, h3[1], 4, "STUCK_ALERT"), (4, 13, 5, "STUCK_ALERT")):
            self.setUp()
            got, con, now = self.stale(stage, hours, moves(stage, to))
            self.assertEqual((self.ctx(con)["stage"], self.clock(con), got["rejected"]), (to, [], got["emitted"]), kind)
            self.assertIn(kind, " ".join(r[0] for r in con.execute("SELECT reason FROM rejected")))

    def test_a_row_that_was_put_on_hold_takes_no_event_of_its_paused_clocks(self):
        for stage, hours in ((0, 5), (1, 5), (2, 3), (3, 5), (5, 13)):
            self.setUp()
            got, con, now = self.stale(stage, hours, [("Head", {"kind": "HOLD", "reason": "x"}, 0)])
            self.assertEqual((self.clock(con), got["accepted"], got["rejected"]), ([], 0, got["emitted"]), stage)
            self.assertIn("on hold", con.execute("SELECT reason FROM rejected ORDER BY id LIMIT 1").fetchone()[0])
        self.send(con, "Head", {"kind": "RESUME"}, "r", now + 1)
        got = scheduler.run_once(con, now + 1 + H, XE)                                                 # the same stay goes on: its key is not burnt by the refusal
        self.assertEqual((got["rejected"], got["duplicate"]), (0, 0))
        self.assertIn("STUCK_ALERT", self.clock(con))

    def test_the_same_stage_again_is_another_stay(self):
        back = [("Head", {"kind": "BUILDER_RELEASED", "reason": "r"}, 0), *moves(1, 2)]
        got, con, now = self.stale(2, 3, back)
        self.assertEqual((self.ctx(con)["stage"], self.clock(con), got["rejected"]), (2, [], got["emitted"]))

    def test_another_stage_entered_in_the_same_second_is_another_stay(self):
        con = self.ledger(XT(1))
        since = self.ctx(con)["stage_since"]
        now, other = since + 5 * H, self.open()
        got = scheduler.run_once(con, now, XE, lambda: self.put(other, [(b, e, since) for b, e, _ in moves(1, 2)], tag="m"))      # recorded late, with the time it happened
        s = self.ctx(con)
        self.assertEqual((s["stage"], s["stage_since"], self.clock(con), got["rejected"]), (2, since, [], got["emitted"]))

    def test_a_cut_alert_for_the_stay_before_is_refused_and_the_next_sweep_sends_it(self):
        t = XT(7)                                                                                      # (old step 7: Merged)
        t.do("Head", {"kind": "CUT_STARTED", "cut": "c1"})
        con = self.ledger(t)
        at = t.s["stage"]
        self.assertEqual(at, 6)
        now = t.ts + 7 * H
        env = next(e for e in scheduler.due("1500", self.ctx(con), now) if e["event"]["kind"] == "CUT_ALERT")
        other = XT(8)
        self.put(con, [(b, e, now - 60 + i) for i, (b, e, _) in enumerate(other.log[len(XT(7).log):])], tag="m")
        s = self.ctx(con)
        self.assertNotEqual((s["stage"], s["stage_since"]), (at, t.s["stage_since"]))
        self.assertEqual(ledger.submit(con, env, XE, now)["status"], "rejected")
        scheduler.run_once(con, now + 60, XE)
        self.assertIn("CUT_ALERT", self.clock(con))

    def test_an_event_without_since_is_taken_as_before(self):
        for held in (False, True):
            t = XT(3)
            if held:
                t.do("Head", {"kind": "HOLD", "reason": "x"})
            self.assertIsNone(t.refused("Scheduler", {"kind": "DEEP_DIVE", "scheduler": 1, "hours": 2, "step": 0}))
            self.assertEqual(t.s["flags"]["sched_step"], 0)

    def test_a_since_that_is_not_the_rows_is_refused_whatever_it_is(self):
        for bad in (1, -1, 0, "x", None, True, 1.5, [], {}, str(XT(3).s["stage_since"])):
            t = XT(3)
            self.assertIn("stay", t.refused("Scheduler", {"kind": "STUCK_CHECK", "scheduler": 1, "since": bad, "stage": 3}) or "", bad)
        t = XT(3)
        self.assertIsNone(t.refused("Scheduler", {"kind": "STUCK_CHECK", "scheduler": 1, "since": t.s["stage_since"]}))      # since alone is enough
        self.assertIsNone(t.refused("FDE", {"kind": "ACTIVITY", "what": "a push", "since": 1}))                                # only the clock's events

    def test_in_a_replay_it_never_refuses(self):
        for hold in (False, True):
            t = XT(3)
            if hold:
                t.do("Head", {"kind": "HOLD", "reason": "x"})
            ev = {"kind": "DEEP_DIVE", "scheduler": 1, "since": 5, "stage": 2, "hours": 2, "step": 0}
            with self.assertRaises(Rejected):
                XE.decide(t._st, "Scheduler", ev, t.ts + 9)
            self.assertEqual(view(XE.decide(t._st, "Scheduler", ev, t.ts + 9, fold=True))["flags"]["sched_step"], 0)

    def test_a_log_of_the_code_before_folds_and_the_table_stays(self):
        con = self.ledger(XT(2))
        s = self.ctx(con)
        now = s["stage_since"] + 3 * H
        for env in scheduler.due("1500", s, now):
            ev = {k: v for k, v in env["event"].items() if k != "since" and (k != "stage" or env["event"]["kind"] in ("STALLED", "STUCK_ALERT"))}       # as it was written before
            self.assertEqual(ledger.submit(con, dict(env, event=ev), XE, now)["status"], "accepted")
        self.put(con, [(b, e, now + 1 + i) for i, (b, e, _) in enumerate(moves(2, 4))], tag="m")
        scheduler.run_once(con, now + 10 * H, XE)
        before = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], before)

    def test_a_row_whose_stage_todays_rules_give_differently_is_still_swept(self):
        t = XT(3)
        t.s["stage"] = 4                                                                               # as if an older rule had left it there
        ev = {"kind": "STUCK_CHECK", "scheduler": 1, "since": t.s["stage_since"], "stage": 4}
        self.assertIsNone(t.refused("Scheduler", ev))
        self.assertEqual(t.stage, 3)


# ---- D3: a CLI command that read a row and writes later ------------------------------------------------------------------------------------------------
CMDS = {
    "own": ["own", "1500", "cap", "--by", "w"],
    "release": ["release", "1500", "1.4", "--by", "w"],
    "dispose": ["dispose", "1500", "superseded", "--ref", "12", "--reason", "r", "--by", "w"],
    "verdict": ["verdict", "1500", "DONE", "--ref", "f.md", "--by", "w"],
    "sizereason": ["sizereason", "1500", "--reason", "big", "--by", "w"],
    "pin": ["correct", "1500", "3", "--pin", "--expires", EXP, "--reason", "r", "--by", "w"],
    "unpin": ["unpin", "1500", "--reason", "r", "--by", "w"],
    "setpr": ["setpr", "1500", "100", "--reason", "r", "--by", "w"],
}


class Slow:
    """The engine of the CLI: `fn` (the other process) runs after the CLI's own check, before its write."""
    versions = XE.versions

    def __init__(self, fn):
        self.fn = fn

    def decide(self, *a, **k):
        got = XE.decide(*a, **k)
        fn, self.fn = self.fn, None
        if fn:
            fn()
        return got


class ChangedWhileWriting(Base):
    def setUp(self):
        super().setUp()
        self.keeper = os.path.join(self.dir, "k.json")
        prs = {str(n): {"title": "row 1500", "body": ""} for n in (100, 200)}
        Path(self.keeper).write_text(json.dumps({"open_prs": prs, "closed_prs": {}}))
        self.con = self.ledger(XT(3))
        self.other = self.open()
        self.now = 1_700_100_000

    def cli(self, argv, engine=XE, con=None):
        out = []
        self.now += 60
        rc = cli.main(list(argv) + (["--keeper", self.keeper] if argv[0] == "setpr" else []) + ["--apply"], con=con or self.con, engine=engine, out=out.append, now=self.now)
        return rc, " ".join(out)

    def test_another_event_in_between_is_exit_3_nothing_is_written_and_the_same_command_again_is_applied_once(self):
        for name, argv in CMDS.items():
            self.setUp()
            if name == "unpin":
                self.send(self.con, "Head", {"kind": "PIN", "reason": "a", "expires": int(EXP)}, "p1", self.now)
            before, rej = self.n(self.con), self.n(self.con, "rejected")
            rc, out = self.cli(argv, Slow(lambda: self.send(self.other, "FDE", {"kind": "ACTIVITY", "what": "a push"}, "a", self.now)))
            self.assertEqual((rc, self.n(self.con), self.n(self.con, "rejected")), (3, before + 1, rej), (name, out))
            self.assertIn("row 1500 changed while writing", out)
            self.assertFalse(self.con.in_transaction)
            rc, out = self.cli(argv)
            self.assertEqual((rc, self.n(self.con), "already applied" in out), (0, before + 2, False), (name, out))
            rc, out = self.cli(argv)
            self.assertEqual((rc, self.n(self.con), "already applied" in out), (0, before + 2, True), (name, out))

    def test_the_same_command_in_between_is_already_applied(self):
        for name, argv in CMDS.items():
            self.setUp()
            if name == "unpin":
                self.send(self.con, "Head", {"kind": "PIN", "reason": "a", "expires": int(EXP)}, "p1", self.now)
            before = self.n(self.con)
            rc, out = self.cli(argv, Slow(lambda: self.assertEqual(self.cli(argv, con=self.other)[0], 0)))
            self.assertEqual((rc, self.n(self.con), "already applied" in out), (0, before + 1, True), (name, out))

    def test_the_same_command_on_the_changed_row_got_in_first_then_it_is_exit_3_and_already_applied(self):
        before = self.n(self.con)

        def first():
            self.send(self.other, "FDE", {"kind": "ACTIVITY", "what": "a push"}, "a", self.now)
            self.assertEqual(self.cli(CMDS["verdict"], con=self.other)[0], 0)
        self.assertEqual(self.cli(CMDS["verdict"], Slow(first))[0], 3)
        rc, out = self.cli(CMDS["verdict"])
        self.assertEqual((rc, self.n(self.con), "already applied" in out), (0, before + 2, True))

    def test_the_pin_of_a_stage_the_row_has_left_is_not_written(self):
        rc, out = self.cli(CMDS["pin"], Slow(lambda: self.put(self.other, [(b, e, self.now) for b, e, _ in moves(3, 4)], tag="m")))
        self.assertEqual((rc, self.ctx(self.con)["stage"], self.ctx(self.con)["pinned"]), (3, 4, None))
        rc, out = self.cli(CMDS["pin"])
        self.assertEqual(rc, 1)
        self.assertIn("is 4 now", out)

    def test_a_pr_the_other_process_set_is_not_replaced(self):
        two = [x.replace("100", "200") for x in CMDS["setpr"]]
        self.assertEqual(self.cli(CMDS["setpr"], Slow(lambda: self.assertEqual(self.cli(two, con=self.other)[0], 0)))[0], 3)
        rc, out = self.cli(CMDS["setpr"])
        self.assertEqual((rc, self.ctx(self.con)["ledger_pr"]), (1, 200))
        self.assertIn("old PR 200 is still open", out)

    def test_an_event_of_another_row_is_no_conflict(self):
        self.put(self.con, XT(3).log, row="1501")
        rc, out = self.cli(CMDS["own"], Slow(lambda: self.send(self.other, "FDE", {"kind": "ACTIVITY", "what": "p"}, "a", self.now, row="1501")))
        self.assertEqual(rc, 0, out)

    def test_an_event_between_the_two_reads_of_the_cli_is_seen(self):
        for first in ("snapshot", "MAX(seq)"):                                                         # the other process writes before the CLI's second read, whichever that is
            self.setUp()
            box = []

            def turn(sql):
                if "SELECT" in sql and ("snapshot" in sql or "MAX(seq)" in sql) and not self.con.in_transaction:
                    box.append(sql)
                    if len(box) == 2:
                        self.assertEqual(self.cli(["own", "1500", "banner", "--by", "x"], con=self.other)[0], 0)
            rc, out = self.cli(CMDS["own"], con=Between(self.con, turn))
            self.assertEqual((rc, self.ctx(self.con)["owner"]), (3, "banner"), out)

    def test_a_twin_that_was_undone_by_another_command_is_planned_again_on_the_row_as_it_is(self):
        two = [x.replace("100", "200") for x in CMDS["setpr"]]

        def twin_then_other():
            self.assertEqual(self.cli(CMDS["setpr"], con=self.other)[0], 0)
            self.send(self.other, "Head", {"kind": "PR_SET", "pr": 200, "reason": "r"}, "u", self.now)
        before = self.n(self.con)
        rc, out = self.cli(CMDS["setpr"], Slow(twin_then_other))
        self.assertEqual((rc, self.ctx(self.con)["ledger_pr"], self.n(self.con)), (1, 200, before + 2), out)
        self.assertIn("old PR 200 is still open", out)
        self.assertEqual(self.cli(two)[0], 1)

    def test_a_twin_that_was_undone_and_then_another_event_is_exit_3_too(self):
        reads = []

        def turn(sql):
            if "MAX(seq)" in sql and not self.con.in_transaction:
                reads.append(sql)
            elif len(reads) >= 2 and sql.startswith("BEGIN") and len(reads) < 99:
                reads.extend([0] * 99)
                self.send(self.other, "FDE", {"kind": "ACTIVITY", "what": "p"}, "a", self.now)

        def twin_then_undone():
            self.assertEqual(self.cli(CMDS["own"], con=self.other)[0], 0)
            self.send(self.other, "Head", {"kind": "OWNER_SET", "owner": "hill"}, "u", self.now)
        before = self.n(self.con)
        rc, out = self.cli(CMDS["own"], Slow(twin_then_undone), Between(self.con, turn))
        self.assertEqual((rc, self.n(self.con), self.ctx(self.con)["owner"]), (3, before + 3, "hill"), out)

    def test_a_command_that_was_written_is_never_called_a_conflict(self):
        done = []

        class Once(Between):
            def execute(self, sql, *a):
                if done:
                    raise sqlite3.OperationalError("database is locked")
                got = self._con.execute(sql, *a)
                if sql == "COMMIT":
                    done.append(1)
                return got
        rc, out = self.cli(CMDS["own"], con=Once(self.con, None))
        self.assertEqual((rc, done, self.ctx(self.con)["owner"]), (0, [1], "cap"), out)

    def test_submit_says_conflict_after_duplicate_and_before_the_machine_and_leaves_nothing_open(self):
        seq = self.n(self.con)
        env = {"ticket": "1500", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "x", "ts": self.now}
        for bad in (seq - 1, seq + 1, 0):
            with self.assertRaises(ledger.Conflict):
                ledger.submit(self.con, env, XE, self.now, seen=bad)
            self.assertFalse(self.con.in_transaction)
        self.assertEqual((self.n(self.con), self.n(self.con, "rejected")), (seq, 0))
        self.assertEqual(ledger.submit(self.con, env, XE, self.now, seen=seq)["status"], "accepted")
        self.assertEqual(ledger.submit(self.con, env, XE, self.now, seen=seq)["status"], "duplicate")
        new = {"ticket": "9", "event": {"kind": "CREATED", "hash": "v", "points": ["AP1"]}, "signed_by": "Head", "order_ref": "x", "ts": self.now}
        self.assertEqual(ledger.submit(self.con, new, XE, self.now, seen=0)["status"], "accepted")


# ---- D4: migrations ------------------------------------------------------------------------------------------------------------------------------------
FILES = sorted(db.MIGRATIONS.glob("*.sql"))


def statements(path):
    out, part = [], ""
    for line in path.read_text().splitlines(True):
        part += line
        if sqlite3.complete_statement(part):
            out.append(part)
            part = ""
    return out


def schema(f):
    con = sqlite3.connect(f)
    out = sorted(tuple(r) for r in con.execute("SELECT type, name, tbl_name, sql FROM sqlite_master"))
    if any(r[1] == "schema_migrations" for r in out):
        out += sorted(tuple(r) for r in con.execute("SELECT name FROM schema_migrations"))
    con.close()
    return out


def fast(f):
    con = db.connect(f)
    con.execute("PRAGMA synchronous = OFF")                                                           # (a killed process, not a power cut: the same file either way)
    return con


class Migrations(Base):
    def fresh(self):
        if not hasattr(Migrations, "_fresh"):
            f = os.path.join(self.dir, "fresh.db")
            db.migrate(db.connect(f)).close()
            Migrations._fresh = schema(f)
        return Migrations._fresh

    def child(self, f, n):
        """A process that ends (as by kill -9) at the n-th statement of its migrate. -> True when it ended there."""
        pid = os.fork()
        if not pid:
            code = 1
            try:
                con, left = fast(f), [n]

                def trace(sql):
                    left[0] -= 1
                    if left[0] < 0:
                        os._exit(9)
                con.set_trace_callback(trace)
                db.migrate(con)
                code = 0
            finally:
                os._exit(code)
        got = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        self.assertIn(got, (0, 9))
        return got == 9

    def test_killed_at_any_statement_the_file_opens_and_is_whole(self):
        want, n = self.fresh(), 0
        while True:
            f = os.path.join(self.dir, f"k{n}.db")
            killed = self.child(f, n)
            con = fast(f)
            try:
                db.migrate(con)
            except sqlite3.Error as e:
                self.fail(f"killed at statement {n}: the next open fails: {e}")
            finally:
                con.close()
            self.assertEqual(schema(f), want, n)
            if not killed:
                break
            n += 1
        self.assertGreater(n, 30)

    def test_a_killed_upgrade_of_a_saved_ledger_keeps_its_events_and_opens(self):
        old = os.path.join(self.dir, "m")
        os.mkdir(old)
        for m in FILES[:5]:
            shutil.copy(m, old)
        con = db.migrate(self.open(), old)
        db.append_event(con, "T1", {"kind": "X"}, "Head", "O1", 1)
        con.close()
        n = 0
        while True:
            f = os.path.join(self.dir, f"u{n}.db")
            shutil.copy(self.f, f)
            killed = self.child(f, n)
            con = db.migrate(db.connect(f))
            self.assertEqual((self.n(con), con.execute("SELECT count(*) FROM schema_migrations").fetchone()[0]), (1, len(FILES)), n)
            con.close()
            if not killed:
                break
            n += 1
        self.assertGreater(n, 6)

    def test_another_process_that_migrates_at_any_moment_does_no_harm(self):
        want = self.fresh()
        for start in ("new", "unlisted", "empty list"):
            n, got_in = 0, 0
            while True:
                f, left, got = os.path.join(self.dir, f"b{start[0]}{n}.db"), [n], []
                con = fast(f)
                if start != "new":
                    for m in FILES[:5]:
                        con.executescript(m.read_text())
                if start == "empty list":
                    con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")

                def trace(sql):
                    left[0] -= 1
                    if left[0] == -1:
                        two = fast(f)
                        two.execute("PRAGMA busy_timeout = 5")
                        try:
                            db.migrate(two)
                            got.append(1)
                        except sqlite3.OperationalError as e:                                          # the one that migrates holds the lock: the other is told, and comes again
                            self.assertIn("locked", str(e))
                        two.close()
                con.set_trace_callback(trace)
                try:
                    db.migrate(con)
                except sqlite3.Error as e:
                    self.fail(f"{start}: the other process came at statement {n}: {e}")
                con.set_trace_callback(None)
                con.close()
                self.assertEqual(schema(f), want, (start, n))
                got_in += len(got)
                if left[0] >= 0:
                    break
                n += 1
            self.assertGreater(got_in, 3, start)

    def test_many_processes_open_one_file_at_once(self):
        for i in range(8):
            f, r, w = os.path.join(self.dir, f"p{i}.db"), *os.pipe()
            pids = []
            if i % 2:                                                                                  # a file of the code that kept no list, with an empty one
                con = fast(f)
                for m in FILES[:5]:
                    con.executescript(m.read_text())
                con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")
                con.close()
            for _ in range(4):
                pid = os.fork()
                if not pid:
                    code = 1
                    try:
                        os.close(w)
                        os.read(r, 1)                                                                 # until the parent lets all go
                        db.migrate(db.connect(f))
                        code = 0
                    finally:
                        os._exit(code)
                pids.append(pid)
            os.close(r)
            os.close(w)
            self.assertEqual([os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in pids], [0] * 4)
            self.assertEqual(schema(f), self.fresh())

    def test_a_migration_that_fails_leaves_nothing_and_says_its_name(self):
        folder = Path(self.dir) / "m"
        shutil.copytree(db.MIGRATIONS, folder)
        bad = folder / "0099_bad.sql"
        con = db.migrate(self.open())
        for text in ("CREATE TABLE good_one (x);\nTHIS IS NOT SQL;\n", "CREATE TABLE good_one (x);\nINSERT INTO schema_migrations (name) VALUES ('0001_scaffold_events_tickets.sql');\n",
                     "CREATE TABLE good_one (x);\nCREATE TRIGGER half BEFORE INSERT ON events BEGIN SELECT 1;\n"):
            bad.write_text(text)
            with self.assertRaises(sqlite3.Error) as e:
                db.migrate(con, folder)
            self.assertIn("0099_bad.sql", str(e.exception))
            self.assertFalse(con.in_transaction)
            self.assertEqual(schema(self.f), self.fresh())
        bad.write_text("-- one; two\nCREATE TABLE a1 (x); CREATE TABLE a2 (x DEFAULT ';');\nCREATE TABLE a3 (x)  -- no semicolon; at the end")
        db.migrate(db.migrate(con, folder), folder)
        self.assertEqual(len(list(con.execute("SELECT 1 FROM sqlite_master WHERE name IN ('a1','a2','a3')"))), 3)

    def test_an_interrupt_leaves_no_transaction_open(self):
        class Stops(sqlite3.Connection):
            def executescript(self, text):
                super().executescript(text)
                raise KeyboardInterrupt()
        con = sqlite3.connect(self.f, isolation_level=None, factory=Stops)
        self.addCleanup(con.close)
        with self.assertRaises(KeyboardInterrupt):
            db.migrate(con)
        self.assertFalse(con.in_transaction)
        db.migrate(self.open()).close()
        self.assertEqual(schema(self.f), self.fresh())

    def test_a_file_the_code_before_left_half_way_is_named_never_taken_for_whole(self):
        whole = half = 0
        for i, m in enumerate(FILES):
            st = statements(m)
            for k in range(0 if i else 1, len(st)):
                for listed in (True, False) if i < 5 else (True,):                                     # (no list, or an empty one: a file from before the list was kept, or a kill in the first file)
                    f = os.path.join(self.dir, f"h{i}-{k}-{listed}.db")
                    con = fast(f)
                    con.execute("CREATE TABLE schema_migrations (name TEXT PRIMARY KEY)")
                    for done in FILES[:i]:
                        con.executescript(done.read_text())
                        if listed:
                            con.execute("INSERT INTO schema_migrations VALUES (?)", (done.name,))
                    for s in st[:k]:
                        con.execute(s)
                    con.close()
                    before = schema(f)
                    con = fast(f)
                    try:
                        db.migrate(con)
                        self.assertEqual(schema(f), self.fresh(), (m.name, k, listed))
                        whole += 1
                    except sqlite3.Error as e:
                        self.assertIn(m.name[:4], str(e), (m.name, k, listed))
                        self.assertIn("half", str(e))
                        self.assertEqual([x for x in schema(f) if len(x) > 1], [x for x in before if len(x) > 1], (m.name, k, listed))      # nothing repaired by guessing
                        half += 1
                    con.close()
        self.assertTrue(whole >= 7 and half > 30, (whole, half))

    def test_a_file_that_is_up_to_date_is_opened_while_another_process_writes(self):
        con = self.ledger()
        con.execute("BEGIN IMMEDIATE")
        two = self.open()
        two.execute("PRAGMA busy_timeout = 20")
        db.migrate(two)
        con.execute("ROLLBACK")

    def test_an_import_finishes_the_migrations_of_a_file_that_was_killed_between_two(self):
        one = os.path.join(self.dir, "m")
        os.mkdir(one)
        shutil.copy(FILES[0], one)
        db.migrate(self.open(), one).close()
        copy = os.path.join(self.dir, "rows.json")
        Path(copy).write_text(json.dumps([{"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.9", "src": "s"}]))
        out = []
        self.assertEqual(importer.main([copy, "--db", self.f, "--apply"], out=out.append), 0, out)
        self.assertEqual([x for x in schema(self.f) if len(x) > 1], [x for x in self.fresh() if len(x) > 1])

    def test_a_rebuild_keeps_what_another_process_put_on_the_table_before_its_lock(self):
        con = self.ledger(XT(3))
        other, box = self.open(), []

        def turn(sql):
            if sql.startswith("BEGIN") and not box:
                box.append(1)
                other.execute("CREATE TRIGGER late BEFORE DELETE ON tickets BEGIN SELECT RAISE(ABORT, 'no'); END")
        ledger.rebuild(Between(con, turn), XE)
        self.assertEqual(len(list(con.execute("SELECT 1 FROM sqlite_master WHERE name='late'"))), 1)


# ---- D5: a worker is never shared over a fork -----------------------------------------------------------------------------------------------------------
class Fork(Base):
    def forked(self, fn, limit=8):
        """Run fn in a forked process. -> what it returned (JSON). A process that does not end within `limit` s is killed by its own alarm."""
        r, w = os.pipe()
        pid = os.fork()
        if not pid:
            code = 1
            try:
                signal.signal(signal.SIGALRM, signal.SIG_DFL)
                signal.alarm(limit)
                os.close(r)
                os.write(w, json.dumps(fn()).encode())
                code = 0
            except BaseException as e:  # noqa: BLE001
                os.write(w, json.dumps(f"{type(e).__name__}: {e}").encode())
            finally:
                os._exit(code)
        os.close(w)

        def wait():
            got = b""
            while part := os.read(r, 65536):
                got += part
            os.close(r)
            os.waitpid(pid, 0)
            return json.loads(got) if got else "ended with no answer"
        return wait

    def ask(self, e, name, n):
        bad = 0
        for i in range(n):
            h = f"{name}-{i}"
            try:
                bad += view(e.decide(None, "Head", {"kind": "CREATED", "hash": h, "points": ["AP1"]}, 100))["body_hash"] != h
            except RuntimeError:
                bad += 1
        return bad

    def test_two_processes_with_an_engine_made_before_the_fork_each_get_their_own_answers(self):
        e = XEngine()
        self.addCleanup(e.close)
        was = e._p.pid
        waits = [self.forked(lambda n=n: [self.ask(e, f"P{n}", 60), e._p.pid]) for n in range(2)]
        mine = self.ask(e, "P", 60)
        got = [w() for w in waits]
        self.assertEqual([g[0] for g in got if isinstance(g, list)], [0, 0], got)
        self.assertEqual((mine, e._p.pid), (0, was))                                                   # the parent keeps its worker, alive
        self.assertIsNone(e._p.poll())
        self.assertEqual(len({was, *(g[1] for g in got)}), 3)

    def test_the_gate_files_are_the_ones_the_engine_read(self):
        folder = Path(self.dir) / "rules"
        shutil.copytree(ROOT / "rulesets", folder)
        e = XEngine(folder)
        self.addCleanup(e.close)
        for g in folder.glob("*.json"):
            g.write_text("{}")
        self.assertEqual(self.forked(lambda: [self.ask(e, "c", 2), e.versions])(), [0, e.versions])

    def test_a_fork_while_another_thread_is_in_a_call_does_not_hang(self):
        e = XEngine()
        self.addCleanup(e.close)
        gate, held = threading.Event(), threading.Event()

        def hold():
            with e._lock:
                held.set()
                gate.wait(9)
        th = threading.Thread(target=hold)
        th.start()
        held.wait(5)
        try:
            got = self.forked(lambda: self.ask(e, "c", 1), limit=4)()
        finally:
            gate.set()
            th.join()
        self.assertEqual(got, 0)

    def test_the_child_holds_no_end_of_the_parents_pipes_and_says_nothing_on_them(self):
        e = XEngine()
        self.addCleanup(e.close)
        kept = e._p                                                                                    # (whoever still holds it keeps no pipe open)
        fds = [f.fileno() for f in (kept.stdin, kept.stdout, kept.stderr)]
        e._p.stdin.write("{half a request")                                                            # in the buffer, not sent

        def child():
            open_ = []
            for fd in fds:
                try:
                    os.fstat(fd)
                    open_.append(fd)
                except OSError:
                    pass
            bad = self.ask(e, "c", 1)
            e.close()
            gc.collect()
            return [open_, bad]
        self.assertEqual(self.forked(child)(), [[], 0])
        os.write(fds[0], b"\n")
        self.assertIn("bad json: Unexpected end", os.read(fds[1], 4096).decode())                      # only the empty line reached the worker
        e._broken = True

    def test_a_child_that_never_used_it_closes_it_without_touching_the_parents_worker(self):
        e = XEngine()
        self.addCleanup(e.close)
        self.assertEqual(self.forked(lambda: [e._p, e.close()])(), [None, None])
        self.assertEqual((self.ask(e, "p", 1), e._p.poll()), (0, None))

    def test_a_fork_of_a_fork(self):
        e = XEngine()
        self.addCleanup(e.close)
        got = self.forked(lambda: [self.ask(e, "c", 1), self.forked(lambda: self.ask(e, "g", 1))(), self.ask(e, "c2", 1)])()
        self.assertEqual(got, [0, 0, 0])

    def test_a_fork_of_a_fork_that_never_used_it(self):
        e = XEngine()
        self.addCleanup(e.close)

        def child():
            said = []
            sys.unraisablehook = lambda u: said.append(str(u.exc_value))                               # what goes wrong in an at-fork call is only printed

            def grandchild():
                return [said, self.ask(e, "g", 1)]
            return self.forked(grandchild)()
        self.assertEqual(self.forked(child)(), [[], 0])


# ---- D7: the read API -----------------------------------------------------------------------------------------------------------------------------------
class Reading(Base):
    def serve(self):
        srv = readapi.make_server(self.f, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = "http://127.0.0.1:%d" % srv.server_address[1]
        real = readapi.open_readonly

        def quick(path):
            con = real(path)
            con.execute("PRAGMA busy_timeout = 30")
            return con
        readapi.open_readonly = quick
        self.addCleanup(setattr, readapi, "open_readonly", real)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.url + path, timeout=8) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
        except Exception as e:  # noqa: BLE001
            return type(e).__name__, {}

    PATHS = ("/api/health", "/api/tickets", "/api/ticket/1500", "/api/history/1500", "/api/gates", "/api/stuck", "/api/rejected")

    def test_a_file_that_cannot_be_read_is_503_with_the_reason_and_the_server_goes_on(self):
        self.ledger(XT(3)).close()
        self.serve()
        self.assertEqual(self.get("/api/health")[0], 200)
        os.rename(self.f, self.f + ".away")
        for p in self.PATHS:
            st, body = self.get(p)
            self.assertEqual((st, body.get("ok")), (503, False), p)
            self.assertIn("unable to open", body["error"])
        Path(self.f).write_text("this is no database, it is a text of some length" * 40)
        self.assertEqual((self.get("/api/health")[0], "not a database" in self.get("/api/health")[1]["error"]), (503, True))
        os.replace(self.f + ".away", self.f)
        for p in self.PATHS:
            self.assertEqual(self.get(p)[0], 200, p)

    def test_a_file_another_process_has_locked_is_503_then_200(self):
        self.ledger(XT(3)).close()
        self.serve()
        con = self.open()
        con.execute("BEGIN EXCLUSIVE")
        st, body = self.get("/api/health")
        con.execute("ROLLBACK")
        self.assertEqual((st, "locked" in body.get("error", "")), (503, True))
        self.assertEqual(self.get("/api/health")[0], 200)

    def test_a_file_without_the_tables_or_the_columns_is_503(self):
        con = self.open()
        con.execute("CREATE TABLE x (a)")
        self.serve()
        self.assertEqual((self.get("/api/health")[0], "no such table" in self.get("/api/health")[1]["error"]), (503, True))
        con.execute("CREATE TABLE tickets (ticket, snapshot, stage, state_since)")
        con.execute("INSERT INTO tickets VALUES ('1500', ?, 3, 5)", (json.dumps(XT(3)._st),))
        st, body = self.get("/api/ticket/1500")
        self.assertEqual((st, bool(body.get("error"))), (503, True))

    def test_what_is_asked_wrongly_is_still_400_and_what_is_not_there_404(self):
        self.ledger(XT(3)).close()
        self.serve()
        self.assertEqual([self.get(p)[0] for p in ("/api/tickets?limit=x", "/api/tickets?limit=0", "/api/ticket/9", "/api/nope", "/")], [400, 400, 404, 404, 404])

    def test_health_is_one_read(self):
        con, other, box = self.ledger(XT(3)), self.open(), []
        seq = self.n(con)

        def turn(sql):
            box.append(sql)
            t = f"N{len(box)}"
            self.send(other, "Head", {"kind": "CREATED", "hash": "v", "points": ["AP1"]}, "c", 1_700_000_000, row=t)
        h = readapi.health(Between(con, turn))
        self.assertEqual((h["events"], h["tickets"]), (h["last_seq"], 1 + h["events"] - seq))
        self.assertEqual(readapi.health(con), {"ok": True, "tickets": self.n(con, "tickets"), "events": self.n(con), "rejected": 0, "last_seq": self.n(con)})
        empty = db.migrate(db.connect())
        self.assertEqual(readapi.health(empty), {"ok": True, "tickets": 0, "events": 0, "rejected": 0, "last_seq": 0})
        ledger.submit(con, {"ticket": "1500", "event": {"kind": "NOPE"}, "signed_by": "Head", "order_ref": "z", "ts": 5}, XE)
        self.assertEqual(readapi.health(con)["rejected"], 1)


# ---- D8: verify -----------------------------------------------------------------------------------------------------------------------------------------
class Verify(Base):
    ROW = {"row": 9, "stage": 2, "title": "t", "owner": "cap", "release": "1.3.9", "src": "s"}

    def setUp(self):
        super().setUp()
        self.con = self.ledger(XT(3))
        importer.import_rows(self.con, [self.ROW], "f.json", 1_700_000_000, XE, append=True)

    def test_what_another_process_writes_meanwhile_is_no_difference(self):
        other, box = self.open(), []

        def turn(sql):
            if not self.con.in_transaction and len(box) < 6:
                box.append(1)
                self.send(other, "FDE", {"kind": "ACTIVITY", "what": "p"}, f"a{len(box)}", 1_700_200_000 + len(box))
        got = importer.verify(Between(self.con, turn), [self.ROW], XE)
        self.assertGreater(len(box), 0)
        self.assertEqual((got["rebuilt_equal"], got["mismatches"], got["rows"]), (True, [], 2))

    def test_a_table_that_is_not_what_its_log_gives_is_still_found(self):
        self.con.execute("UPDATE tickets SET blocked_by='typed in' WHERE ticket='9'")
        self.assertFalse(importer.verify(self.con, [self.ROW], XE)["rebuilt_equal"])
        self.assertTrue(importer.verify(self.con, [self.ROW], XE)["rebuilt_equal"])

    def test_the_rows_it_compares_with_the_copy_are_the_rebuilt_ones(self):
        got = importer.verify(self.con, [dict(self.ROW, owner="hill")], XE)
        self.assertEqual((got["rebuilt_equal"], got["mismatches"], got["rows"]), (True, [("9", "owner", "hill", "cap")], 2))


if __name__ == "__main__":
    unittest.main()
