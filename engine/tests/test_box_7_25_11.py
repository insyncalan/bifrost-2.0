"""Box 7 (25-11, free test-only boxes): (A) two writer processes on ONE file, 500 orders, each order sent by both (a retry), with retries on a busy file: each order is on record once, nothing is lost, the
rows equal a rebuild; (B) a process killed (os._exit, as by kill -9) at EVERY statement of a REOPEN that lands alarms and refused facts (the commit of submit is its last statement; one run ends after it): the file is
whole (integrity_check), holds all of the REOPEN or none of it, rebuilds to the same rows, and the retry of the same order ends in the same log as an uninterrupted run. The kill is a test-only trace hook in a child
process of this file; no code is changed. LIMIT: a killed process, not a power cut; no network file system."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import H1, REQ, XT  # noqa: E402

CLOSE = {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"}
TOLD = (("FDE", {"kind": "BODY_EDITED", "hash": "v2"}), ("Head", {"kind": "SCOPE_CHANGE"}), ("CI", {"kind": "NEW_COMMIT", "head": "b" * 40, "size": 9}),
        ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"}), ("FDE", {"kind": "POINTS_EDITED"}), ("CI", {"kind": "PR_REVERTED"}), ("CI", {"kind": "MERGE_STATE", "state": "dirty"}))
REOPEN = {"ticket": "T", "event": {"kind": "REOPEN"}, "signed_by": "Head", "order_ref": "REOPEN-1"}


def fast(f):
    con = db.connect(f)
    con.execute("PRAGMA synchronous = OFF")
    return con


def tables(con):
    return {t: [tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in ("events", "tickets", "rejected")}


class A_TwoWriters(unittest.TestCase):
    TICKETS, PER = 100, 5          # 500 orders

    def test_500_orders_two_processes_each_order_sent_by_both_land_once_and_nothing_is_lost(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "l.db")
        db.migrate(db.connect(f)).close()
        log = XT(4).log[:self.PER]
        self.assertEqual(len(log), self.PER)
        orders = [(f"T{t:03d}", n, {"ticket": f"T{t:03d}", "event": ev, "signed_by": by, "order_ref": f"O-{t:03d}-{n}", "ts": 1000 + n}) for t in range(self.TICKETS) for n, (by, ev, _) in enumerate(log)]
        self.assertEqual(len(orders), 500)

        def writer(rev):
            pid = os.fork()
            if pid:
                return pid
            code = 1
            try:
                con, eng, mine = db.connect(f, ), XEngine(), 0
                con.execute("PRAGMA busy_timeout = 100")                  # a short wait: a busy file is retried below, as a caller would
                by_t = {}
                for o in orders:
                    by_t.setdefault(o[0], []).append(o)
                keys = sorted(by_t, reverse=rev)
                for k in keys:
                    for _, n, env in by_t[k]:
                        for attempt in range(400):                        # the order is sent again until the door answers
                            try:
                                got = ledger.submit(con, dict(env, ts=env["ts"]), eng)
                            except sqlite3.OperationalError:
                                time.sleep(0.002)
                                continue
                            if got["status"] in ("accepted", "duplicate"):
                                mine += got["status"] == "accepted"
                                break
                            time.sleep(0.002)
                        else:
                            os._exit(3)
                code = 0
            except BaseException:
                code = 4
            finally:
                os._exit(code)
        p1, p2 = writer(False), writer(True)
        codes = [os.waitstatus_to_exitcode(os.waitpid(p, 0)[1]) for p in (p1, p2)]
        self.assertEqual(codes, [0, 0])
        con = db.connect(f)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        rows = con.execute("SELECT ticket, order_ref, event FROM events ORDER BY seq").fetchall()
        refs = [r["order_ref"] for r in rows]
        self.assertEqual(len(refs), 500, "an order was lost or written twice")
        self.assertEqual(sorted(refs), sorted(o[2]["order_ref"] for o in orders))
        self.assertEqual(len(set(refs)), 500)
        self.assertEqual(con.execute("SELECT count(*) FROM rejected").fetchone()[0], 0)
        for t in {o[0] for o in orders}:           # each row's own log is in the order of its sends
            self.assertEqual([r["order_ref"] for r in rows if r["ticket"] == t], [f"O-{t[1:]}-{n}" for n in range(self.PER)], t)
        eng = XEngine()
        self.addCleanup(eng.close)
        before, after = ledger.rebuild(con, eng)
        self.assertEqual(before, after)
        self.assertEqual(len(after), self.TICKETS)


class B_KillAtEveryStatementOfAReopen(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.base = os.path.join(self.dir, "base.db")
        con, eng = db.migrate(db.connect(self.base)), XEngine()
        self.addCleanup(eng.close)
        self.eng = eng
        t = XT(6)
        n = 0
        for by, ev, ts in t.log:
            n += 1
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"p{n}", "ts": ts}, eng)["status"], "accepted")
        ts = t.log[-1][2] + 60
        self.assertEqual(ledger.submit(con, {"ticket": "T", "event": dict(CLOSE), "signed_by": "Head", "order_ref": "CL", "ts": ts}, eng)["status"], "accepted")
        for i, (by, ev) in enumerate(TOLD):
            got = ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"told{i}", "ts": ts + 10 + i}, eng)
            self.assertIn(got["status"], ("accepted", "rejected"), got)
        self.assertTrue(view(ledger.load_state(con, "T"))["closed"])
        self.assertGreater(con.execute("SELECT count(*) FROM rejected").fetchone()[0], 3)       # the refused facts wait in `rejected`
        self.ts = ts + 100
        con.close()

    def env(self):
        return dict(REOPEN, ts=self.ts)

    def child(self, f, n):
        """A child process that opens `f` and sends the REOPEN; it ends (os._exit(9)) when statement n starts. -> (exit code, number of statements it ran when it finished)."""
        r, w = os.pipe()
        pid = os.fork()
        if not pid:
            code = 1
            try:
                os.close(r)
                con, eng, seen = fast(f), XEngine(), [0]

                def trace(sql):
                    if n is not None and seen[0] >= n:
                        os._exit(9)
                    seen[0] += 1
                con.set_trace_callback(trace)
                got = ledger.submit(con, self.env(), eng)
                os.write(w, json.dumps([got["status"], seen[0]]).encode())
                code = 0
            finally:
                os._exit(code)
        os.close(w)
        out = os.read(r, 1000)
        os.close(r)
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        return code, (json.loads(out) if out else None)

    def snap(self, f):
        con = fast(f)
        try:
            return tables(con)
        finally:
            con.close()

    def test_killed_at_every_statement_of_a_reopen_with_landings_the_file_is_whole(self):
        ref = os.path.join(self.dir, "ref.db")
        shutil.copy(self.base, ref)
        code, out = self.child(ref, None)
        self.assertEqual((code, out[0]), (0, "accepted"))
        total = out[1]
        full = self.snap(ref)
        old = self.snap(self.base)
        kinds = [json.loads(r[2])["kind"] for r in full["events"]]
        landed = [k for k in kinds[len(old["events"]):] if k != "REOPEN"]
        self.assertGreaterEqual(len(landed), 3, kinds[len(old["events"]):])                # the alarms and facts landed: it is a REOPEN with landings
        self.assertGreater(total, 10)
        committed_at = None
        for n in range(total + 2):
            f = os.path.join(self.dir, f"k{n}.db")
            shutil.copy(self.base, f)
            code, out = self.child(f, n)
            self.assertIn(code, (0, 9), n)
            got = self.snap(f)
            con = fast(f)
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok", n)
            self.assertFalse(con.in_transaction)
            db.migrate(con)
            con.close()
            if got == old:
                state = "none"
            elif got["events"] == full["events"] and got["tickets"] == full["tickets"]:
                state = "all"
                committed_at = n if committed_at is None else committed_at
            else:
                self.fail(f"killed at statement {n} of {total}: the file is neither the old one nor the whole reopened one (events {len(got['events'])} of {len(old['events'])}/{len(full['events'])}, rejected {len(got['rejected'])})")
            if committed_at is not None:
                self.assertEqual(state, "all", f"once the REOPEN is written, a later kill (statement {n}) must keep it")
            # the file after the kill rebuilds to its own rows, and a retry of the order gives the log of an uninterrupted run
            con = fast(f)
            before, after = ledger.rebuild(con, self.eng)
            self.assertEqual(before, after, n)
            con.close()
            code, out = self.child(f, None)
            self.assertEqual((code, out[0]), (0, "accepted" if state == "none" else "duplicate"), n)
            end = self.snap(f)
            self.assertEqual([r[2] for r in end["events"]], [r[2] for r in full["events"]], f"retry after a kill at {n}")
            self.assertEqual(end["tickets"], full["tickets"], n)
            self.assertEqual(len(end["rejected"]), len(full["rejected"]), n)
        self.assertIsNotNone(committed_at)
        self.assertEqual(committed_at, total, "the REOPEN, with its landings, is written by the last statement (the COMMIT) and by no earlier one")


class C_TheLockIsTakenFirst(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.f = os.path.join(self.dir, "l.db")
        db.migrate(db.connect(self.f)).close()
        self.eng = XEngine()
        self.addCleanup(self.eng.close)
        self.a, self.b = db.connect(self.f), db.connect(self.f)
        self.addCleanup(self.a.close)
        self.addCleanup(self.b.close)
        self.b.execute("PRAGMA busy_timeout = 0")
        for n, (by, ev, ts) in enumerate(XT(2).log):
            self.assertEqual(self.sent(self.a, ev, by, f"p{n}", ts)["status"], "accepted")
        self.ts = ts + 60

    def sent(self, con, ev, by, ref, ts):
        return ledger.submit(con, {"ticket": "T", "event": dict(ev), "signed_by": by, "order_ref": ref, "ts": ts}, self.eng)

    def during(self, call):
        """`call` on connection a; before each of its statements after the BEGIN the other connection tries to write. -> (what call gave, what the other got)."""
        tried = []

        def trace(sql):
            if sql.startswith("BEGIN") or sql.startswith("COMMIT"):
                return
            try:
                self.b.execute("BEGIN IMMEDIATE")
                self.b.execute("INSERT INTO rejected (ts, ticket, signed_by, reason, payload) VALUES (1, 'U', 'FDE', 'x', '{}')")
                self.b.execute("COMMIT")
                tried.append("written")
            except sqlite3.OperationalError as e:
                if self.b.in_transaction:
                    self.b.execute("ROLLBACK")
                tried.append(str(e))
        self.a.set_trace_callback(trace)
        try:
            got = call()
        finally:
            self.a.set_trace_callback(None)
        return got, tried

    def test_no_writer_comes_between_the_statements_of_a_submit(self):
        got, tried = self.during(lambda: self.sent(self.a, {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts))
        self.assertEqual((got["status"], set(tried)), ("accepted", {"database is locked"}))
        self.assertGreater(len(tried), 2)
        got, tried = self.during(lambda: self.sent(self.a, {"kind": "REOPEN"}, "Head", "y", self.ts))      # and of a refused one
        self.assertEqual((got["status"], set(tried)), ("rejected", {"database is locked"}))

    def test_no_writer_comes_between_the_statements_of_a_rebuild(self):
        (before, after), tried = self.during(lambda: ledger.rebuild(self.a, self.eng))
        self.assertEqual((before, set(tried)), (after, {"database is locked"}))
        self.assertGreater(len(tried), 5)
        self.assertEqual(self.sent(self.b, {"kind": "HEADER_EDITED"}, "FDE", "x", self.ts)["status"], "accepted")      # after it the writer gets in, and nothing of theirs is lost
        before, after = ledger.rebuild(self.a, self.eng)
        self.assertEqual(before, after)
        self.assertEqual(self.a.execute("SELECT count(*) FROM events").fetchone()[0], len(XT(2).log) + 1)

    def test_a_retry_is_a_duplicate_whatever_the_machine_would_say_now(self):
        ev = {"kind": "HOLD", "reason": "r"}
        first = self.sent(self.a, ev, "Head", "h", self.ts)
        self.assertEqual(first["status"], "accepted")
        for con in (self.a, self.b):                                                                   # on hold already: the machine would refuse a second HOLD
            self.assertEqual(self.sent(con, ev, "Head", "h", self.ts + 60), {"status": "duplicate", "seq": first["seq"]})
            got = self.sent(con, {"kind": "HEADER_EDITED"}, "Head", "h", self.ts + 60)                 # moved with the Human's Q61/Q62 (26-11 13:05, FINAL; the Head 13:07): was {"status": "duplicate", "seq": first["seq"]} for another event under the order too ("as built"); now refused aloud, naming the op that holds the order
            self.assertEqual((got["status"], "already used by HOLD" in got["reason"]), ("rejected", True), got)
        self.assertEqual(self.a.execute("SELECT count(*) FROM rejected").fetchone()[0], 2)             # moved with the Human's Q61 (26-11 13:05, FINAL): was 0; each refused other event is listed (one from each connection)
        self.assertEqual(self.sent(self.a, ev, "Head", "h2", self.ts + 60)["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
