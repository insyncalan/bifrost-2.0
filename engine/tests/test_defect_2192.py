"""Row 2192: the rework tick and the rework notify path (Hawkeye's hostile read, items 1 to 6; items 8 to 11 are out of scope).
AP1 the tick passes if_rev to move() and re-checks stage, stopped and hold on the FRESH row; AP2 a pass closes the job, the notify path reads the ticket state, a new head makes a new job;
AP3 notify validates failing, lead and head per row, dry equals apply; AP4 notify is at least once without a double send (a SENDING marker before the send, no Dubai day in the key, a bounded send budget);
AP5 a non-dict legacy --db row is NOT CHECKED for that row.
Fakes only: a fake KV ledger (it plans with the real kv_ledger.plan_move and keeps a revision per row), temp outbox files, a recording sender; no real KV, say.sh, crontab or clock.
LIMIT: the live sender, the live KV read of notify and the cron line are NOT CHECKED (nothing here is installed)."""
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
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import db, kv_ledger, notifier  # noqa: E402
import rework_notify  # noqa: E402
import rework_tick as rt  # noqa: E402

H, OLD, NEW = "a" * 40, "b" * 40, "c" * 40
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}
NOW = 1796000000


def facts(head=H, failed=OLD, proofs=None, lead="lead-a"):
    return {"lead": lead, "failed_head": failed, "fixed_head": head, "pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": {k: head for k in GOOD} if proofs is None else proofs, "read_head": head}


def row4r(**k):
    return dict({"stage": 4, "sub_state": "rework", "stage_numbering": 2}, **k)


class FakeKV:
    """rows() hands out the snapshot; `drift` (a function) changes the real rows right AFTER the snapshot was read (the window of the outbox I/O). get() gives (row, revision); move() obeys if_rev as the real one does and plans on the FRESH row."""
    def __init__(self, rows, drift=None):
        self.r, self.rev, self.drift, self.calls = rows, {t: 1 for t in rows}, drift, []

    def rows(self):
        snap = json.loads(json.dumps(self.r))
        if self.drift:
            self.drift(self)
            self.drift = None
        return snap

    def get(self, t):
        return (json.loads(json.dumps(self.r[t])), self.rev[t]) if t in self.r else None

    def failed_lines(self):
        return []

    def close(self):
        pass

    def change(self, t, row):
        self.r[t] = row
        self.rev[t] += 1

    def move(self, ticket, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=None, allow_hashless=False):
        self.calls.append(dict(ticket=ticket, step=step, if_rev=if_rev, fields=fields))
        if if_rev is not None and self.rev[ticket] != if_rev:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % ticket)
        p = kv_ledger.plan_move(self.r.get(ticket), ticket, step, sub_state)
        if p["changed"] and fields:
            p["new"] = dict(p["new"], **fields)
        if p["changed"] and apply:
            self.change(ticket, p["new"])
        return dict(ticket=p["ticket"], frm=p["frm"], to=p["to"], sub=p["sub"], applied=bool(p["changed"] and apply), rev=self.rev[ticket])


class Sender:
    def __init__(self, fail=False, crash_after=None):
        self.calls, self.fail, self.crash_after = [], fail, crash_after

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        if self.crash_after is not None and len(self.calls) >= self.crash_after:
            raise KeyboardInterrupt("killed after the message went out")      # BaseException: nothing after the send runs
        if self.fail:
            raise RuntimeError("say.sh failed")


def make_outbox(path, jobs=(), now=NOW):
    con = notifier.open_outbox(path)
    put = rt.outbox_writer(con, now)
    for t, lead, head, failing in jobs:
        put({"ticket": t, "head": head, "queue": None, "job": {"ticket": t, "lead": lead, "kind": "rework", "failing": failing, "head": head}})
    con.close()


def notify(path, apply=False, sender=None, now=NOW, **kw):
    out, err = io.StringIO(), io.StringIO()
    con = notifier.open_outbox(path) if apply else None
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rework_notify.main(["--outbox", path] + (["--apply"] if apply else []), sender=sender, con=con, now=now, **kw)
    finally:
        if con is not None:
            con.close()
    return rc, out.getvalue(), err.getvalue()


class Defect2192(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.ob = os.path.join(self.d.name, "outbox.sqlite")

    def tick(self, kv, apply=True, prs=None):
        return rt.run_kv(kv, {"5": facts()} if prs is None else prs, now=NOW, apply=apply, outbox=self.ob)

    def test_rework_tick_rechecks_the_fresh_row(self):      # AP1
        def to5(kv):
            kv.change("5", {"stage": 5, "stage_numbering": 2})

        def to2(kv):
            kv.change("5", {"stage": 2, "stage_numbering": 2})

        def held(kv):
            kv.change("5", row4r(stopped="x", work="hold"))
        for name, drift in (("merged", to5), ("stage 2", to2), ("stopped and held", held)):
            kv = FakeKV({"5": row4r()}, drift=drift)
            rep = self.tick(kv)
            expect = {"merged": {"stage": 5, "stage_numbering": 2}, "stage 2": {"stage": 2, "stage_numbering": 2}, "stopped and held": row4r(stopped="x", work="hold")}[name]
            self.assertEqual(kv.r["5"], expect, name)      # the row changed after the snapshot is NOT moved (it stays as the other writer left it)
            self.assertEqual(rep["not_checked"] and rep["not_checked"][0]["ticket"], "5", name)
            self.assertTrue(all(c["step"] != "4" or c["if_rev"] == 1 for c in kv.calls), (name, kv.calls))
        kv = FakeKV({"5": row4r()})
        self.tick(kv)
        self.assertEqual((kv.r["5"]["stage"], kv.r["5"]["sub_state"], kv.calls[0]["if_rev"]), (4, "ready_to_merge", 1))      # an unchanged row still moves, with the revision of the fresh read

    def test_a_pass_closes_the_job_and_notify_reads_the_ticket_state(self):      # AP2
        job = {"head": OLD[:8], "lead": "lead-a", "opened_at": "2026-12-01", "closed_at": None}
        kv = FakeKV({"5": row4r(rework_job=job)})
        self.tick(kv)
        self.assertEqual(kv.r["5"]["sub_state"], "ready_to_merge")
        self.assertTrue(kv.r["5"]["rework_job"]["closed_at"], kv.r["5"])      # (1) a pass closes the job (same write as the move)
        make_outbox(self.ob, jobs=[("7", "lead-b", OLD[:8], ["x"]), ("8", "lead-c", OLD[:8], ["y"])])
        s = Sender()
        rc, out, err = notify(self.ob, True, s, tickets={"7": 5, "8": 4})
        self.assertEqual([c[0] for c in s.calls], ["lead-c"], (out, err))      # (2) ticket 7 is at stage 5: no notice
        kv = FakeKV({"9": row4r(rework_job={"head": OLD[:8], "lead": "lead-a", "opened_at": "x", "closed_at": None})})      # (3) an open job of an old head does not hold a fail of a NEW head
        rep = rt.run_kv(kv, {"9": facts(head=NEW, failed=H, proofs={})}, now=NOW, apply=True, outbox=self.ob)
        self.assertEqual((rep["held"], [j["ticket"] for j in rep["jobs"]]), ([], ["9"]), rep)

    def test_notify_validates_per_row_and_dry_equals_apply(self):      # AP3
        make_outbox(self.ob, jobs=[("11", "lead-a", "dddddddd", 5), ("12", "lead-b", "eeeeeeee", ["ok step"]), ("13", "  ", "ffffffff", ["z"]),
                                   ("14", "lead-d", "        ", ["z"]), ("15", ["l"], "aaaaaaaa", ["z"]), ("16", "lead-e", "11111111", "tests")])
        rc, dry_out, dry_err = notify(self.ob)
        s = Sender()
        rc2, out, err = notify(self.ob, True, s)
        would = [x for x in dry_out.splitlines() if x.startswith("would send")]
        self.assertEqual(len(would), 1, dry_out)      # dry: the one good row; apply: the same one row
        self.assertEqual([c[0] for c in s.calls], ["lead-b"], err)
        self.assertIn("lead-b", s.calls[0][1])      # the lead name is in the text
        self.assertEqual(dry_err.count("NOT CHECKED"), 5, dry_err)      # the five bad rows are NOT CHECKED for THEIR row, in dry and in apply
        self.assertEqual(err.count("NOT CHECKED"), 5, err)
        self.assertEqual((rc, rc2), (2, 2))

    def test_notify_is_at_least_once_without_a_double_send(self):      # AP4
        make_outbox(self.ob, jobs=[("21", "lead-a", "aaaaaaaa", ["step"])])
        s = Sender(crash_after=1)
        with self.assertRaises(KeyboardInterrupt):      # (1) a kill right after the send: the row stays unmarked
            notify(self.ob, True, s, now=NOW)
        s2 = Sender()
        notify(self.ob, True, s2, now=NOW + 60)      # inside the run window: nothing again
        self.assertEqual(s2.calls, [])
        notify(self.ob, True, s2, now=NOW + 1200)      # older than the run timeout: ONE re-send, then never again
        notify(self.ob, True, s2, now=NOW + 2400)
        self.assertEqual(len(s2.calls), 1, s2.calls)
        make_outbox(self.ob, jobs=[("22", "lead-a", "bbbbbbbb", ["step"])], now=NOW)      # (2) the midnight variant: the key has no Dubai day
        t0 = 1796068770      # 23:59:30 Dubai 2026-12-0x: 30 s later it is the next Dubai day
        s3 = Sender(crash_after=1)
        with self.assertRaises(KeyboardInterrupt):
            notify(self.ob, True, s3, now=t0)
        s4 = Sender()
        notify(self.ob, True, s4, now=t0 + 60)
        self.assertEqual([c for c in s4.calls if c[0] == "lead-a" and "22" in c[1]], [])
        make_outbox(self.ob, jobs=[("%d" % (30 + i), "lead-z", "%08d" % i, ["s"]) for i in range(7)])      # (3) 7 failing jobs: the budget of one run stays under the cron timeout (540 s, 30 s a send)
        s5 = Sender(fail=True)
        notify(self.ob, True, s5, now=NOW + 5000)
        self.assertLess(len(s5.calls) * 30, 540, len(s5.calls))

    def test_a_non_dict_legacy_row_is_not_checked(self):      # AP5
        path = os.path.join(self.d.name, "ledger.sqlite")
        con = db.migrate(db.connect(path))
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?, 1, 4, NULL, 'active', ?, 1)", ("31", json.dumps(["not", "a", "dict"])))
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?, 2, 4, NULL, 'active', ?, 1)", ("32", json.dumps({"state": "4R", "work": "active"})))
        con.commit()
        con.close()
        rep = rt.run(path, {"32": facts()})
        self.assertTrue(any(x["ticket"] == "31" and "NOT CHECKED" in x["why"] for x in rep["not_checked"]), rep["not_checked"])
        self.assertTrue(any(q["ticket"] == "32" for q in rep["queue"]), rep)      # the good row is still decided

    def bounded(self, fn, secs=20):
        """run fn in a daemon thread: a hang FAILS the test instead of freezing the suite (a blocked sqlite3.connect cannot be interrupted)"""
        import threading
        box = {}
        th = threading.Thread(target=lambda: box.update(v=fn()), daemon=True)
        th.start()
        th.join(secs)
        self.assertFalse(th.is_alive(), "the call hangs")
        return box.get("v")

    def test_a_fifo_outbox_is_not_checked_and_does_not_hang(self):      # Hawkeye 09:0x: --kv --apply with a FIFO as --outbox hung at sqlite3.connect
        fifo = os.path.join(self.d.name, "fifo.sqlite")
        os.mkfifo(fifo)
        link = os.path.join(self.d.name, "link.sqlite")
        os.symlink(self.ob, link)
        for apply in (True, False):
            for target in (fifo, link):
                with self.subTest(apply=apply, outbox=os.path.basename(target)):
                    kv = FakeKV({"5": row4r()})
                    rep = self.bounded(lambda: rt.run_kv(kv, {"5": facts()}, now=NOW, apply=apply, outbox=target))
                    self.assertTrue(any(x["ticket"] == "5" for x in rep["not_checked"]), rep)      # the ticket is NOT CHECKED, nothing moved
                    self.assertEqual(kv.r["5"], row4r())
        self.assertFalse(os.path.exists(self.ob))      # a refused link made nothing

    def test_main_with_a_fifo_outbox_exits_2_and_does_not_hang(self):      # the CLI path: main --kv --apply --outbox FIFO
        fifo = os.path.join(self.d.name, "fifo2.sqlite")
        os.mkfifo(fifo)
        prs = os.path.join(self.d.name, "prs.json")
        with open(prs, "w") as fh:
            json.dump({"5": facts()}, fh)
        kv = FakeKV({"5": row4r()})
        out, err = io.StringIO(), io.StringIO()

        def go():
            with mock.patch.object(rt.kv_ledger, "cli_open", lambda name: kv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return rt.main(["--kv", "--apply", "--outbox", fifo, "--prs", prs])
        self.assertEqual(self.bounded(go), 2, (out.getvalue(), err.getvalue()))
        self.assertEqual(kv.r["5"], row4r())

    def test_a_missing_revision_is_not_checked(self):      # Hawkeye LIMIT: kv.get with rev None ran with if_rev None
        kv = FakeKV({"5": row4r()})
        kv.get = lambda t: (json.loads(json.dumps(kv.r[t])), None)
        rep = self.tick(kv)
        self.assertEqual(kv.r["5"], row4r())
        self.assertTrue(any("no revision" in x["why"] for x in rep["not_checked"]), rep)

    def test_an_escape_in_a_failing_step_never_goes_raw_into_the_notice(self):      # Hawkeye LIMIT: ESC or NUL went raw into the notice
        make_outbox(self.ob, jobs=[("41", "lead-a", "aaaaaaaa", ["ok step"]), ("42", "lead-b", "bbbbbbbb", ["bad\x1b[31m step"]), ("43", "lead-c", "cccccccc", ["nul\x00"])])
        s = Sender()
        rc, out, err = notify(self.ob, True, s)
        self.assertEqual(sorted(c[0] for c in s.calls), ["lead-a", "lead-b", "lead-c"], err)
        for c in s.calls:
            self.assertTrue(all(ch.isprintable() for ch in " ".join(str(x) for x in c)), c)

    def test_an_open_job_of_an_old_head_does_not_hold_a_new_head_on_the_db_path(self):      # Hawkeye: job_heads_db had no test
        path = os.path.join(self.d.name, "db-ledger.sqlite")
        con = db.migrate(db.connect(path))
        con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES (?, 1, 4, NULL, 'active', ?, 1)", ("51", json.dumps({"state": "4R", "work": "active"})))
        con.commit()
        con.close()
        first = rt.run(path, {"51": facts(head=H, failed=OLD, proofs={})}, apply=True, now=10)
        self.assertEqual([j["ticket"] for j in first["jobs"]], ["51"], first)
        same = rt.run(path, {"51": facts(head=H, failed=OLD, proofs={})}, apply=True, now=20)
        self.assertEqual((same["held"], same["jobs"]), (["51"], []), same)      # the same head: held by the open job
        new = rt.run(path, {"51": facts(head=NEW, failed=H, proofs={})}, apply=True, now=30)
        self.assertEqual(([j["ticket"] for j in new["jobs"]], new["held"]), (["51"], []), new)      # a NEW head: a new job, not held by the old one


if __name__ == "__main__":
    unittest.main()
