"""Row 2341 (defect): the exit_tick --kv chain, pinned on fixtures. Facts file, feed run log and a fake KV in; the stage move 2 -> 3 (or a refusal) out.
Fakes only: a fake KV ledger, temp files, an injected runner and clock; no real KV, GitHub, Dum-E, wo.py or crontab."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import exit_tick  # noqa: E402
import exit_tick_run  # noqa: E402
import ready_fix_tick  # noqa: E402  (row 2361)

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 15, 9, 14, tzinfo=DUBAI)       # the :14 cron minute
HEAD = "c" * 40
URL = "https://github.com/insyncalan/bifrost-2.0/pull/%d"
NAMED = ["engine/tests/test_x.py::A::test_1"]
ROW = {"stage": 2, "stage_numbering": 2, "gh_state": {"head_sha": HEAD}, "builder": "Cap"}


def facts(ticket, head, pr=7):
    sig = {"head": head, "pr": pr, "ticket": ticket, "actor": "builder-login", "time": "t"}
    return {"ticket": ticket, "head": head, "ready_for_qa": sig, "named_tests": NAMED, "tests_in_change": NAMED, "tests_changed": NAMED,
            "pre_ci": {"head": head, "result": "pass"}, "scan": {"head": head, "result": "clean"}}


def trig(ticket, head, pr, time="2026-12-15T09:00:00+04:00"):
    return {"name": "READY_FOR_QA", "ticket": ticket, "head_sha": head, "actor": "builder-login", "time": time, "evidence": URL % pr,
            "event_id": "github:pr:%d:ready:%s:%s" % (pr, head, time)}


class FakeKV:
    """rows() / get() / failed_lines() / close() / move() as KVLedger; one revision per row; every move call is recorded"""
    def __init__(self, rows):
        self.r, self.rev, self.calls = rows, {t: 1 for t in rows}, []

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], self.rev[t]) if t in self.r else None

    def close(self):
        pass

    def move(self, ticket, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=None):
        self.calls.append(dict(ticket=ticket, step=step, cmd=cmd, apply=apply, if_rev=if_rev))
        if if_rev is not None and self.rev[ticket] != if_rev:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % ticket)
        p = kv_ledger.plan_move(self.r.get(ticket), ticket, step, sub_state)
        ok = p["changed"] and apply
        if ok:
            self.r[ticket] = p["new"]
            self.rev[ticket] += 1
        return dict(ticket=p["ticket"], frm=p["frm"], to=p["to"], sub=p["sub"], applied=bool(ok), rev=self.rev[ticket])

    def writes(self):
        return [c for c in self.calls if c["apply"] is True]


class Chain(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []

    def p(self, n):
        return os.path.join(self.sd, n)

    def seed(self, events, facts_age_minutes=5, ticket="1990", done=None):
        """the state folder the cron line names: run log, fresh facts file, 3 clean dry lines in a row, an optional done file"""
        with open(self.p("feed-runlog.jsonl"), "w") as f:
            f.write(json.dumps({"poll": "ok", "trigger_log": events, "ts": 1}) + "\n")
        fp = self.p("exit-facts.json")
        Path(fp).write_text(json.dumps({ticket: facts(ticket, HEAD)}))
        t = NOW.timestamp() - facts_age_minutes * 60
        os.utime(fp, (t, t))
        clean = {"ts": "2026-12-15 09:00", "mode": "dry", "rc": 0, "summary": "s"}
        Path(self.p("exit-tick-runs.jsonl")).write_text("".join(json.dumps(clean) + "\n" for _ in range(3)))
        if done is not None:
            Path(self.p("exit-done.json")).write_text(json.dumps(done))

    def done(self):
        with open(self.p("exit-done.json")) as f:
            return json.load(f)

    def wrapper_apply(self, kv):
        """exit_tick_run --kv --apply; its runner starts the REAL exit_tick.main in this process on the fake KV"""
        calls = []

        def runner(cmd):
            calls.append(list(cmd))
            lines = []
            err = io.StringIO()
            with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: kv), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *x, **y: {"status": "done"})), contextlib.redirect_stderr(err):
                rc = exit_tick.main(cmd[2:], out=lines.append)
            return rc, "\n".join(lines)
        rc = exit_tick_run.main(["--state-dir", self.sd, "--kv", "--runlog", self.p("feed-runlog.jsonl"), "--apply"],
                                runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, calls

    def test_a_fresh_pass_moves_a_stage_2_row_to_3(self):
        self.seed([trig("1990", HEAD, 7)])
        kv = FakeKV({"1990": dict(ROW)})
        rc, calls = self.wrapper_apply(kv)
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(len(calls), 1)
        self.assertIn("--kv", calls[0])
        self.assertIn("--apply", calls[0])
        self.assertEqual(len(kv.writes()), 1, kv.calls)                              # 1 write
        w = kv.writes()[0]
        self.assertEqual((w["ticket"], w["step"], w["cmd"]), ("1990", "3", "exit-tick"))
        self.assertEqual(w["if_rev"], 1)                                              # if_rev set to the revision read
        self.assertEqual((kv.r["1990"]["stage"], kv.r["1990"]["sub_state"]), (3, "qa"))
        self.assertEqual(self.done(), [["1990", HEAD]])
        self.assertTrue(any("written=1" in x for x in self.out), self.out)

    def test_a_facts_file_older_than_30_minutes_refuses_apply(self):
        self.seed([trig("1990", HEAD, 7)], facts_age_minutes=31)
        kv = FakeKV({"1990": dict(ROW)})
        rc, calls = self.wrapper_apply(kv)
        self.assertEqual(rc, 2, self.out)                                             # exit 2
        self.assertEqual(calls, [])                                                   # the tool never started
        self.assertEqual(kv.calls, [])                                                # 0 writes
        self.assertEqual(kv.r["1990"]["stage"], 2)
        self.assertTrue(any("exit-facts.json is older than 30 minutes" in x for x in self.out), self.out)
        self.assertFalse(os.path.exists(self.p("exit-done.json")))
        # the control: the same state with a 29 minute old facts file is allowed
        self.out.clear()
        self.seed([trig("1990", HEAD, 7)], facts_age_minutes=29)
        rc, calls = self.wrapper_apply(kv)
        self.assertEqual((rc, len(calls), len(kv.writes())), (0, 1, 1), self.out)

    def test_print_cron_kv_names_runlog_and_kv_without_apply(self):
        out = []
        rc = exit_tick_run.main(["--print-cron", "--state-dir", "/st", "--python", "/v/bin/python", "--checkout", "/co", "--kv", "--runlog", "/st/feed-runlog.jsonl"],
                                out=out.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(out), 2)                                                 # 2 lines printed
        self.assertTrue(out[1].startswith("14 * * * * "), out[1])
        self.assertIn(" --kv", out[1])
        self.assertIn(" --runlog /st/feed-runlog.jsonl", out[1])
        self.assertEqual("\n".join(out).count("--apply"), 0)                          # 0 --apply

    def test_a_stage_2_row_without_a_ready_for_qa_event_is_not_moved(self):
        self.seed([trig("7777", HEAD, 9)])                                            # an event for another ticket only
        kv = FakeKV({"1990": dict(ROW)})
        rc, calls = self.wrapper_apply(kv)
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(kv.writes(), [])                                             # 0 writes
        self.assertEqual(kv.r["1990"]["stage"], 2)
        lines = [x for x in self.out if x.startswith("NOT CHECKED: ticket 1990:")]
        self.assertEqual(len(lines), 1, self.out)                                     # 1 NOT CHECKED line
        self.assertIn("no READY_FOR_QA event", lines[0])
        self.assertFalse(os.path.exists(self.p("exit-done.json")))

    def test_a_head_already_in_the_done_file_is_not_moved_again(self):
        self.seed([trig("1990", HEAD, 7)], done=[["1990", HEAD]])
        kv = FakeKV({"1990": dict(ROW)})
        rc, calls = self.wrapper_apply(kv)
        self.assertEqual(len(calls), 1)
        self.assertEqual(kv.writes(), [])                                             # 0 writes
        self.assertEqual(kv.r["1990"]["stage"], 2)
        self.assertEqual(self.done(), [["1990", HEAD]])
        self.assertTrue(any("written=0" in x for x in self.out), self.out)


if __name__ == "__main__":
    unittest.main()
