"""Row NEW-N1a (G11): exit_tick --kv moves the KV row 2 -> 3 on a passed exit check. Fakes only: a fake KV ledger (it plans with the real kv_ledger.plan_move and keeps revisions), temp files, a temp outbox file; no real KV, GitHub, wo.py or crontab."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import exit_tick  # noqa: E402
import ready_fix_tick  # noqa: E402  # row 2361

H1, H2 = "a" * 40, "b" * 40
URL = "https://github.com/insyncalan/bifrost-2.0/pull/%d"
NAMED = ["engine/tests/test_x.py::A::test_1"]
OLD2 = {"stage": 2}
NEW2 = {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": H1}}      # row 2180: a row with no readable gh_state head no longer moves


def facts(ticket, head, scan="clean", pr=7):
    sig = {"head": head, "pr": pr, "ticket": ticket, "actor": "builder-login", "time": "t"}
    return {"ticket": ticket, "head": head, "ready_for_qa": sig, "named_tests": NAMED, "tests_in_change": NAMED, "tests_changed": NAMED,
            "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": scan}}


def trig(ticket, head, pr, time="2026-12-02T20:00:00+04:00"):
    return {"name": "READY_FOR_QA", "ticket": ticket, "head_sha": head, "actor": "builder-login", "time": time, "evidence": URL % pr, "event_id": "github:pr:%d:ready:%s:%s" % (pr, head, time)}


class FakeKV:
    """rows() / get() / failed_lines() / close() / move() as KVLedger; keeps one revision per row; every move call is recorded"""
    def __init__(self, rows):
        self.r, self.rev, self.calls, self.closed, self.gets = rows, {t: 1 for t in rows}, [], False, 0
        self.applied_ok, self.bump_before_move = True, False

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        self.gets += 1
        return (self.r[t], self.rev[t]) if t in self.r else None

    def close(self):
        self.closed = True

    def move(self, ticket, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=None):
        self.calls.append(dict(ticket=ticket, step=step, cmd=cmd, reason=reason, apply=apply, if_rev=if_rev))
        if self.bump_before_move:
            self.rev[ticket] += 1
        if if_rev is not None and self.rev[ticket] != if_rev:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % ticket)
        p = kv_ledger.plan_move(self.r.get(ticket), ticket, step, sub_state)
        ok = p["changed"] and apply and self.applied_ok
        if ok:
            self.r[ticket] = p["new"]
            self.rev[ticket] += 1
        return dict(ticket=p["ticket"], frm=p["frm"], to=p["to"], sub=p["sub"], applied=bool(ok), rev=self.rev[ticket])


def boom(*a, **k):
    raise AssertionError("opened")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = []

    def p(self, name):
        return os.path.join(self.tmp.name, name)

    def wj(self, name, obj):
        with open(self.p(name), "w") as f:
            json.dump(obj, f)
        return self.p(name)

    def runlog(self, *log):
        with open(self.p("runs.jsonl"), "w") as f:
            f.write(json.dumps({"poll": "ok", "trigger_log": list(log), "ts": 1}) + "\n")
        return self.p("runs.jsonl")

    def run_main(self, kv, args, opened=None):
        def opener(by, wo_dir=None, stage_sender=None):  # row 2361: open_live now takes stage_sender
            if opened is not None:
                opened.append(by)
            return kv
        err = io.StringIO()
        # row 2361: load_dume patched, the tower dume client is absent
        with mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *x, **y: {"status": "done"})), mock.patch.object(kv_ledger, "open_live", opener), contextlib.redirect_stderr(err):
            rc = exit_tick.main(args, out=self.out.append)
        self.err = err.getvalue()
        return rc

    def setup_one(self, row=NEW2, scan="clean", t="1990", head=H1):
        kv = FakeKV({t: dict(row)})
        return kv, self.runlog(trig(t, head, 7)), self.wj("facts.json", {t: facts(t, head, scan)})

    def apply_args(self, log, fp):
        return ["--kv", "--runlog", log, "--facts", fp, "--apply", "--outbox", self.p("o.db"), "--done", self.p("done.json")]

    def jobs(self):
        if not os.path.exists(self.p("o.db")):
            return []
        con = sqlite3.connect(self.p("o.db"))
        try:
            return con.execute("SELECT ticket, idem_key FROM outbox WHERE kind = 'EXIT_CHECK_JOB'").fetchall()
        finally:
            con.close()

    def done(self):
        return json.load(open(self.p("done.json"))) if os.path.exists(self.p("done.json")) else None


class Source(Base):
    def test_stage_two_rows_and_builder_come_from_the_kv(self):
        kv = FakeKV({"1990": dict(NEW2, builder="Cap"), "1991": dict(NEW2, builder=7), "1992": dict(NEW2)})
        log = self.runlog(trig("1990", H1, 7), trig("1991", H1, 8), trig("1992", H1, 9))
        fp = self.wj("f.json", {"1990": facts("1990", H1, "dirty"), "1991": facts("1991", H1, "dirty", 8), "1992": facts("1992", H1, "dirty", 9)})
        opened = []
        self.assertEqual(self.run_main(kv, ["--kv", "--runlog", log, "--facts", fp], opened), 0)      # row 2365: 1991/1992 NOT CHECKED beside a checked 1990
        self.assertEqual(opened, ["exit-tick"])
        self.assertIn("would write: ticket 1990 job exit_check_failed to Cap, failing scan_clean", self.out)
        text = "\n".join(self.out)
        self.assertIn("NOT CHECKED: ticket 1991: no builder named", text)       # a builder that is not text is None
        self.assertIn("NOT CHECKED: ticket 1992: no builder named", text)
        self.assertIn("exit_tick tickets=3 checked=3 jobs=1 written=0 not_checked=2", self.out)
        # the signal checks are the same as today: a run log head that is not 40-hex is NOT CHECKED
        bad = self.runlog(dict(trig("1990", H1, 7), head_sha="abc"))
        self.out.clear()
        self.run_main(kv, ["--kv", "--runlog", bad, "--facts", fp])
        self.assertIn("NOT CHECKED: ticket 1990: the READY_FOR_QA event has no 40-hex head, the exit check was not run", self.out)

    def test_other_stages_are_not_driven_and_a_rerun_moves_nothing(self):
        rows = {"1": dict(NEW2, stage=0), "2": dict(NEW2, stage=1), "3": dict(NEW2, stage=3, sub_state="qa"), "4": dict(NEW2, stage=4, sub_state="rework"),
                "5": dict(NEW2, stage=5), "6": dict(NEW2, stage=6), "7": dict(NEW2, stage=2, sub_state="qa"), "8": dict(NEW2, stage=99), "1990": dict(NEW2, builder="Cap")}
        kv = FakeKV(rows)
        log = self.runlog(*[trig(t, H1, 7) for t in rows])
        fp = self.wj("f.json", {t: facts(t, H1) for t in rows})
        self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 0)       # rows outside the rules are listed NOT CHECKED and skipped (row 2365: 1990 was checked)
        self.assertEqual([c["ticket"] for c in kv.calls], ["1990"])
        text = "\n".join(self.out)
        self.assertIn("stage 99", text)
        self.assertIn("sub_state 'qa'", text)
        self.assertEqual(kv.r["1990"]["stage"], 3)
        self.out.clear()
        kv.calls.clear()
        self.run_main(kv, self.apply_args(log, fp))
        self.assertEqual(kv.calls, [])
        self.assertIn("exit_tick tickets=0 checked=0 jobs=0 written=0 not_checked=2", self.out)


class Args(Base):
    def test_kv_with_db_or_tickets_or_no_runlog_is_refused_before_opening(self):
        log, fp = self.runlog(), self.wj("f.json", {})
        tf = self.wj("t.json", {})
        for argv in (["--kv", "--runlog", log, "--db", self.p("l.db")], ["--kv", "--runlog", log, "--tickets", tf], ["--kv", "--facts", fp], ["--kv", "--tickets", tf]):
            self.out.clear()
            with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
                self.assertEqual(exit_tick.main(argv, out=self.out.append), 2, argv)
            self.assertEqual(self.out, ["REFUSED: --kv needs --runlog and takes neither --db nor --tickets"])
        self.assertFalse(os.path.exists(self.p("l.db")))

    def test_apply_needs_outbox_and_done(self):
        log, fp = self.runlog(), self.wj("f.json", {})
        for argv in (["--kv", "--runlog", log, "--apply", "--done", self.p("d.json")], ["--kv", "--runlog", log, "--apply", "--outbox", self.p("o.db")], ["--kv", "--runlog", log, "--apply"]):
            self.out.clear()
            with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
                self.assertEqual(exit_tick.main(argv, out=self.out.append), 2, argv)
            self.assertEqual(self.out, ["REFUSED: --kv --apply needs --outbox and --done (the job rows and the checked heads must be kept)", exit_tick.NO_COUNTS])
        self.assertFalse(os.path.exists(self.p("o.db")))


class Dry(Base):
    def test_dry_kv_writes_nothing(self):
        for scan in ("clean", "dirty"):
            kv, log, fp = self.setup_one(scan=scan)
            kv.r["1990"]["builder"] = "Cap"
            self.out.clear()
            with mock.patch.object(sqlite3, "connect", boom):
                self.assertEqual(self.run_main(kv, ["--kv", "--runlog", log, "--facts", fp, "--outbox", self.p("o.db"), "--done", self.p("done.json")]), 0)
            self.assertTrue(all(c["apply"] is not True for c in kv.calls), kv.calls)
            self.assertEqual(kv.r["1990"]["stage"], 2)
            self.assertFalse(os.path.exists(self.p("o.db")))
            self.assertFalse(os.path.exists(self.p("done.json")))
            self.assertTrue(any(x.startswith("would write:") for x in self.out), self.out)
            self.assertFalse(any(x.startswith("written:") or "writer=" in x for x in self.out), self.out)
            self.assertTrue(kv.closed)


class Pass(Base):
    def test_a_pass_moves_the_kv_row_from_2_to_3_once(self):
        for row, want in ((NEW2, {"stage": 3, "sub_state": "qa", "stage_numbering": 2, "gh_state": {"head_sha": H1}}),):   # the OLD2 case (a row without stage_numbering) is refused now: kv_ledger.engine_view raises NotChecked
            kv, log, fp = self.setup_one(row=row)
            self.out.clear()
            if os.path.exists(self.p("done.json")):
                os.remove(self.p("done.json"))
            self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 0, self.out)
            self.assertEqual(len(kv.calls), 1)
            c = kv.calls[0]
            self.assertEqual((c["ticket"], c["step"], c["cmd"], c["apply"], c["if_rev"]), ("1990", "3", "exit-tick", True, 1))
            self.assertEqual(c["reason"], "BUILD_EXIT_CHECKED pass head " + H1[:8])
            self.assertEqual(kv.r["1990"], want)
            self.assertEqual(self.done(), [["1990", H1]])
            self.assertEqual(self.jobs(), [])
            self.assertIn("written: ticket 1990 BUILD_EXIT_CHECKED pass head " + H1[:8], self.out)
            self.assertIn("exit_tick writer=kv-move+outbox-job", self.out)
            self.assertLess(self.out.index("exit_tick writer=kv-move+outbox-job"), self.out.index("exit_tick tickets=1 checked=1 jobs=0 written=1 not_checked=0"))
            self.out.clear()
            self.run_main(kv, self.apply_args(log, fp))
            self.assertEqual(len(kv.calls), 1)
        # the one old-numbered case kept: a row without stage_numbering 2 is refused (NOT CHECKED), nothing moved
        kv, log, fp = self.setup_one(row=OLD2)
        self.out.clear()
        os.remove(self.p("done.json"))
        self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 2, self.out)
        self.assertEqual(kv.calls, [])
        self.assertEqual(kv.r["1990"], OLD2)
        self.assertIn("NOT CHECKED: ticket 1990: stage_numbering None is not 2", self.out)

    def test_a_move_that_did_not_happen_is_not_checked_and_not_done(self):
        kv, log, fp = self.setup_one()
        kv.applied_ok = False
        self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 2)
        self.assertIn("NOT CHECKED: ticket 1990: the KV move 2 -> 3 wrote nothing", self.out)
        self.assertIn("exit_tick tickets=1 checked=0 jobs=0 written=0 not_checked=1", self.out)
        self.assertIsNone(self.done())
        self.assertEqual(self.jobs(), [])
        # a revision that changed
        kv, log, fp = self.setup_one()
        kv.bump_before_move = True
        self.out.clear()
        self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1990: ") and "changed since the read" in x for x in self.out), self.out)
        self.assertEqual(kv.r["1990"]["stage"], 2)
        self.assertIsNone(self.done())
        # a guard that refuses
        kv, log, fp = self.setup_one()
        kv.move = mock.Mock(side_effect=kv_ledger.NotChecked("NOT CHECKED: the guard refused"))
        self.out.clear()
        self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1990: ") and "guard refused" in x for x in self.out), self.out)
        self.assertIsNone(self.done())


class Fail(Base):
    def test_a_fail_writes_one_job_row_and_no_move(self):
        kv, log, fp = self.setup_one(scan="dirty")
        kv.r["1990"]["builder"] = "Cap"
        self.assertEqual(self.run_main(kv, self.apply_args(log, fp)), 0, self.out)
        self.assertEqual(kv.calls, [])
        self.assertEqual(kv.r["1990"]["stage"], 2)
        self.assertEqual(self.jobs(), [("1990", "EXIT_CHECK_JOB:1990:" + H1[:8])])
        self.assertEqual(self.done(), [["1990", H1]])
        # same key twice = one row (the done file is gone, the head is taken again)
        os.remove(self.p("done.json"))
        self.run_main(kv, self.apply_args(log, fp))
        self.assertEqual(len(self.jobs()), 1)
        # no builder: NOT CHECKED, no job
        kv2, log2, fp2 = self.setup_one(scan="dirty", t="1991")
        os.remove(self.p("o.db"))
        self.out.clear()
        self.assertEqual(self.run_main(kv2, self.apply_args(log2, fp2)), 2)
        self.assertIn("NOT CHECKED: ticket 1991: no builder named, the job has nobody to go to", self.out)
        self.assertEqual(self.jobs(), [])
        self.assertEqual(kv2.calls, [])


class Hostile(Base):
    def test_bad_inputs_are_not_checked_and_interrupts_propagate(self):
        kv, log, fp = self.setup_one()
        # the KV cannot be opened
        err = io.StringIO()
        self.out.clear()
        with mock.patch.object(kv_ledger, "open_live", mock.Mock(side_effect=kv_ledger.NotChecked("NOT CHECKED: no KV"))), contextlib.redirect_stderr(err):
            self.assertEqual(exit_tick.main(["--kv", "--runlog", log, "--facts", fp], out=self.out.append), 2)
        self.assertEqual(self.out, [exit_tick.NO_COUNTS])
        self.assertIn("no KV", err.getvalue())
        # hostile run logs
        os.symlink(log, self.p("link.jsonl"))
        os.mkfifo(self.p("fifo.jsonl"))
        big = self.p("big.jsonl")
        with open(big, "wb") as f:
            f.write(b"\n" * (70 * 1024 * 1024))
        cases = {"link": self.p("link.jsonl"), "fifo": self.p("fifo.jsonl"), "big": big}
        for name, data in (("utf", b"\xff\xfe\n"), ("nested", b"[" * 100000 + b"]" * 100000 + b"\n"), ("notjson", b"nope\n")):
            with open(self.p(name), "wb") as f:
                f.write(data)
            cases[name] = self.p(name)
        for name, path in cases.items():
            self.out.clear()
            rc = self.run_main(kv, ["--kv", "--runlog", path, "--facts", fp])
            if name == "big":
                self.assertIn(rc, (0, 2))        # only the last MAX_INPUT bytes are read, all blank
                continue
            self.assertEqual(rc, 2, name)
            self.assertTrue(self.out[0].startswith("NOT CHECKED:"), (name, self.out))
            self.assertEqual(self.out[-1], exit_tick.NO_COUNTS, name)
        # interrupts propagate
        for exc in (KeyboardInterrupt, SystemExit):
            kv.rows = mock.Mock(side_effect=exc)
            with self.assertRaises(exc):
                self.run_main(kv, ["--kv", "--runlog", log, "--facts", fp])
        kv.rows = mock.Mock(side_effect=RuntimeError("x"))
        self.out.clear()
        self.assertEqual(self.run_main(kv, ["--kv", "--runlog", log, "--facts", fp]), 2)
        self.assertEqual(self.out[-1], exit_tick.NO_COUNTS)
        self.assertTrue(kv.closed)


class Regress(Base):
    def test_db_path_prints_the_same_lines_as_before(self):
        tf = self.wj("t.json", {"1990": {"stage": 2, "ready_for_qa": {"head": H1, "pr": 7, "ticket": "1990", "actor": "a", "time": "t"}, "builder": "Cap"}})
        fp = self.wj("f.json", {"1990": facts("1990", H1, "dirty")})
        self.assertEqual(exit_tick.main(["--tickets", tf, "--facts", fp], out=self.out.append), 0)
        self.assertEqual(self.out, ["would write: ticket 1990 BUILD_EXIT_CHECKED fail head " + H1[:8], "would write: ticket 1990 job exit_check_failed to Cap, failing scan_clean", "exit_tick tickets=1 checked=1 jobs=1 written=0 not_checked=0"])
        self.out.clear()
        self.assertEqual(exit_tick.main(["--tickets", tf, "--facts", fp, "--apply", "--done", self.p("d.json")], out=self.out.append), 2)
        self.assertEqual(self.out, [exit_tick.REFUSED_APPLY, exit_tick.NO_COUNTS])
        self.out.clear()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(exit_tick.main(["--tickets", tf, "--runlog", "x"], out=self.out.append), 2)
        src = open(os.path.join(HERE, "..", "..", "tools", "exit_tick.py")).read()
        self.assertEqual(len([x for x in src.split("\n") if x.startswith("LIMIT:")]), 2)


if __name__ == "__main__":
    unittest.main()
