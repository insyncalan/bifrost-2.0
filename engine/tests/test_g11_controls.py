"""Row 1924 piece A: the headless controls (pause, resume, hold, release, switch) and their log. The KV, the clock and every folder are fakes or temporary; nothing starts a process."""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = 1800000000


def tool():
    import controls
    return controls


class Rec:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    async def __call__(self, b, key, new, **kw):
        if self.fail:
            raise self.fail
        self.calls.append((b, key, new, kw))
        return 99


class Kvl:
    def __init__(self, rows, rev=7, fail=None):
        self.rows, self.rev, self.b, self.log_path = rows, rev, "BUCKET", "LOG"
        self.guard = type("G", (), {})()
        self.guard.write = Rec(fail)

    def get(self, t):
        return (self.rows[t], self.rev) if t in self.rows else None

    def _run(self, c):
        import asyncio
        return asyncio.run(c)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctl = os.path.join(self.tmp.name, "ctl")
        self.state = os.path.join(self.tmp.name, "state")
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.repo, "tools"))
        os.makedirs(self.state)

    def run_cmd(self, *argv, kvl=None):
        lines = []
        rc = tool().main(list(argv) + ["--controls", self.ctl, "--state-dir", self.state, "--repo", self.repo],
                         opener=lambda by: kvl, clock=lambda: NOW, out=lines.append, env={})
        return rc, lines

    def files(self):
        return sorted(os.path.join(r, f) for base in (self.ctl, self.state) for r, _, fs in os.walk(base) for f in fs)

    def log(self):
        p = os.path.join(self.ctl, "controls-log.jsonl")
        return [json.loads(x) for x in open(p) if x.strip()] if os.path.exists(p) else []

    def runner(self, name):
        open(os.path.join(self.repo, "tools", name), "w").write("x\n")

    def evidence(self, n=3):
        p = os.path.join(self.tmp.name, "ev.txt")
        open(p, "w").write("".join("WOULD HOLD %d: held by x\n" % i for i in range(n)) + "\n")
        return p


class Dry(Base):
    def test_dry_by_default_and_a_name_and_a_reason_are_required(self):
        kvl = Kvl({"12": {"hold": ""}, "13": {"hold": "lead"}})
        cmds = [("pause", "sweep"), ("resume", "pickup"), ("hold", "12", "lead"), ("release", "13"), ("switch", "controls", "live")]
        self.runner("controls.py")
        os.makedirs(self.ctl)
        open(os.path.join(self.ctl, "pickup.pause"), "w").write("{}")
        before = self.files()
        for c in cmds:
            rc, out = self.run_cmd(*c, "--by", "ops", "--reason", "why", kvl=kvl)
            self.assertEqual((rc, len(out), out[0].startswith("WOULD ")), (0, 1, True), (c, out))
            for bad in (["--reason", "why"], ["--by", "ops"], ["--by", " ", "--reason", "why"], ["--by", "ops", "--reason", ""]):
                rc, out = self.run_cmd(*c, *bad, kvl=kvl)
                self.assertEqual(rc, 2, (c, bad))
                self.assertTrue(out[0].startswith("REFUSED:"), out)
        self.assertEqual((self.files(), kvl.guard.write.calls), (before, []))


class Pause(Base):
    def test_pause_and_resume_change_one_file_and_add_one_log_line(self):
        rc, out = self.run_cmd("pause", "sweep", "--by", "ops", "--reason", "check", "--apply")
        f = os.path.join(self.ctl, "sweep.pause")
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(json.load(open(f))), ["at", "by", "reason"])
        self.assertEqual((len(self.log()), self.files()), (1, sorted([f, os.path.join(self.ctl, "controls-log.jsonl")])))
        self.assertEqual(sorted(self.log()[0]), ["after", "before", "by", "cmd", "reason", "target", "ts"])
        rc, out = self.run_cmd("pause", "sweep", "--by", "ops", "--reason", "again", "--apply")
        self.assertEqual((rc, len(self.log()), "noop" in out[0]), (0, 1, True))
        rc, out = self.run_cmd("resume", "sweep", "--by", "ops", "--reason", "done", "--apply")
        self.assertEqual((rc, os.path.exists(f), len(self.log())), (0, False, 2))
        self.assertEqual(self.run_cmd("pause", "other", "--by", "ops", "--reason", "x", "--apply")[0], 2)

    def test_a_log_that_cannot_be_written_changes_nothing(self):
        os.makedirs(os.path.join(self.ctl, "controls-log.jsonl"))
        self.assertEqual(self.run_cmd("pause", "pickup", "--by", "ops", "--reason", "x", "--apply")[0], 2)
        self.assertFalse(os.path.exists(os.path.join(self.ctl, "pickup.pause")))


class Hold(Base):
    def test_hold_and_release_are_one_guarded_write_each_with_a_name_and_a_reason(self):
        kvl = Kvl({"12": {"hold": "", "stage": 3}})
        rc, out = self.run_cmd("hold", "12", "lead", "--by", "ops", "--reason", "wait", "--apply", kvl=kvl)
        self.assertEqual(rc, 0)
        self.assertEqual(len(kvl.guard.write.calls), 1)
        b, key, new, kw = kvl.guard.write.calls[0]
        self.assertEqual((key, kw["last"], kw["mode"], new["hold"], new["stage"], new["ts"], new["by"]), ("12", 7, "update", "lead", 3, NOW, "ops"))
        self.assertEqual((new["hold_why"], new["hold_reason"]), (dict(by="ops", reason="wait", at=NOW), "wait"))      # both: the ledger check I16 reads hold_reason
        self.assertEqual(new["dirty"], dict(fields=["hold"], rev=None, at=NOW))
        self.assertEqual(len(self.log()), 1)
        held = Kvl({"12": new})
        rc, out = self.run_cmd("hold", "12", "lead", "--by", "ops", "--reason", "wait", "--apply", kvl=held)
        self.assertEqual((rc, held.guard.write.calls), (0, []))
        rc, out = self.run_cmd("hold", "12", "other", "--by", "ops", "--reason", "wait", "--apply", kvl=held)
        self.assertEqual((rc, held.guard.write.calls, out[0].startswith("REFUSED")), (1, [], True))
        rc, out = self.run_cmd("release", "12", "--by", "ops", "--reason", "go", "--apply", kvl=held)
        new2 = held.guard.write.calls[0][2]
        self.assertEqual((rc, len(held.guard.write.calls), new2["hold"], "hold_why" in new2 or "hold_reason" in new2), (0, 1, "", False))
        free = Kvl({"12": {"hold": ""}})
        rc, out = self.run_cmd("release", "12", "--by", "ops", "--reason", "go", "--apply", kvl=free)
        self.assertEqual((rc, free.guard.write.calls), (0, []))

    def test_a_missing_row_or_a_failed_write_is_not_checked(self):
        for kvl in (Kvl({}), Kvl({"12": {"hold": ""}}, fail=RuntimeError("revision changed"))):
            rc, out = self.run_cmd("hold", "12", "lead", "--by", "ops", "--reason", "w", "--apply", kvl=kvl)
            self.assertEqual((rc, out[-1][:11], kvl.guard.write.calls), (2, "NOT CHECKED", []), out)


class Switch(Base):
    def test_one_logged_command_switches_a_job_live_and_back(self):
        self.runner("cut_run.py")
        ev = self.evidence()
        live = os.path.join(self.state, "cut.apply")
        rc, out = self.run_cmd("switch", "cut", "live", "--by", "ops", "--reason", "go", "--apply")
        self.assertEqual((rc, os.path.exists(live)), (2, False))
        short = os.path.join(self.tmp.name, "short.txt")
        open(short, "w").write("a\n\nb\n")
        for e in (short, "none.txt"):
            rc, out = self.run_cmd("switch", "cut", "live", "--by", "ops", "--reason", "go", "--evidence", e, "--apply")
            self.assertEqual((rc, os.path.exists(live)), (2, False))
        rc, out = self.run_cmd("switch", "cut", "live", "--by", "ops", "--reason", "go", "--evidence", ev, "--apply")
        self.assertEqual((rc, os.path.exists(live)), (0, True))
        e = self.log()[0]
        self.assertEqual((e["evidence_sha256"], e["evidence_lines"]), (hashlib.sha256(open(ev, "rb").read()).hexdigest(), 3))
        rc, out = self.run_cmd("switch", "cut", "shadow", "--by", "ops", "--reason", "back", "--apply")
        self.assertEqual((rc, os.path.exists(live), len(self.log())), (0, False, 2))

    def test_switch_queue_tick_live_and_back_moves_only_the_send_file(self):
        self.runner("queue_tick_run.py")
        ev = self.evidence()
        send = os.path.join(self.state, "queue-tick.send")
        logf = os.path.join(self.ctl, "controls-log.jsonl")
        rc, out = self.run_cmd("switch", "queue-tick", "live", "--by", "ops", "--reason", "go", "--evidence", ev, "--apply")
        self.assertEqual((rc, os.path.exists(send), len(self.log())), (0, True, 1), out)
        self.assertEqual(self.files(), sorted([logf, send]))
        rc, out = self.run_cmd("switch", "queue-tick", "shadow", "--by", "ops", "--reason", "back", "--apply")
        self.assertEqual((rc, os.path.exists(send), len(self.log())), (0, False, 2), out)
        self.assertEqual(self.files(), [logf])

    def test_unknown_missing_runner_and_unbuilt_jobs_are_refused_by_name(self):
        ev = self.evidence()
        for job in ("nope", "release-tick", "queue-tick", "merge-failed", "sweep-tick", "merge-tick", "ready-driver"):
            rc, out = self.run_cmd("switch", job, "live", "--by", "ops", "--reason", "go", "--evidence", ev, "--apply")
            self.assertEqual((rc, out[0].startswith("REFUSED:") and job in out[0]), (2, True), job)
        self.assertEqual(self.files(), [])
