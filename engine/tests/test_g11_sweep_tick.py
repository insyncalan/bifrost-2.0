"""G11 row 1915: tools/sweep_tick.py, the caller of the sweep runner: dry by default, live only with --apply --state through guard.write, one lock, a kill switch, exit codes 0/1/2."""
import asyncio
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import kv_ledger, sweep_runner  # noqa: E402

NOW = 1000000
H = 3600


class Guard:
    def __init__(self):
        self.calls = []

    async def write(self, bucket, key, new, **kw):
        self.calls.append((key, new, kw))
        return 2


class Stub:
    """A stand-in for the opened KVLedger: rows, get, _run, guard, close."""
    def __init__(self, rows):
        self.r, self.guard, self.b, self.by, self.log_path = rows, Guard(), object(), "sweep-tick", None
        self.opened_closed = 0

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], 1) if t in self.r else None

    def _run(self, coro):
        return asyncio.run(coro)

    def close(self):
        self.opened_closed += 1


def row(stage, **kw):
    return {"stage": stage, "stage_numbering": 2, "entered": 1, "title": "t", **kw}


def read(name, ticket):
    return {"x": 1}


def good(name, ticket, data):
    return True


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        open(os.path.join(self.sd, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED
        self.addCleanup(self.td.cleanup)
        self.lines = []

    def within(self, fn):
        """-> [result] of fn() run in a thread; a call that blocks (a FIFO) fails this test, not the suite."""
        res = []
        t = threading.Thread(target=lambda: res.append(fn()), daemon=True)
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive(), "blocked on a FIFO")
        return res

    def go(self, rows, *args, kv=None, **kw):
        self.kv = kv or Stub(rows)
        kw.setdefault("now", NOW)
        kw.setdefault("env", {})
        return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, **kw)


class Dry(Base):
    def test_dry_run_prints_one_line_per_ticket_and_writes_nothing(self):
        rows = {"1": row(0, entered=NOW - 2 * H), "2": row(1, entered=NOW - 2 * H)}
        rc = self.go(rows, gather=read, verify=good, events={"2": [{"event": "READY_CHECK_PASSED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]})
        self.assertEqual(rc, 0)
        self.assertEqual(self.lines[0], "sweep 1 stage 0 hour 2 rung intake_check pass")
        self.assertEqual(self.lines[1], "sweep 2 stage 1 hour 1 rung intake_check pass")
        self.assertEqual(self.lines[-1], "sweep tick visits=2 waiting=0 pass=2 fail=0 not_checked=0 would_write=0 shadow=True")
        self.assertEqual(len(self.lines), 3)
        self.assertEqual(self.kv.guard.calls, [])
        self.assertEqual(sorted(os.listdir(self.sd)), ["closed-by-hand.jsonl", "sweep-tick.lock"])

    def test_unread_gather_and_missing_clock_are_not_checked_never_pass(self):
        rows = {"1": row(0, entered=NOW), "2": row(2), "3": row(4, sub_state="rework"), "4": row(1, closed_by_hand=True), "5": row(9)}
        rc = self.go(rows)
        self.assertEqual(rc, 2)
        text = "\n".join(self.lines)
        self.assertNotIn(" pass\n", text + "\n")
        self.assertIn("pass=0 fail=0", text)
        self.assertIn("sweep 1 stage 0 hour 0 rung intake_check not checked", text)
        self.assertIn("NOT CHECKED: ticket 1: no verdict for intake_clean", text)
        self.assertIn("NOT CHECKED: ticket 2: no stage clock start for stage 2", text)
        self.assertIn("NOT CHECKED: ticket 3: no stage clock start for stage 4R", text)       # rework made 4R
        self.assertNotIn("ticket 4", text)                                                      # closed by hand: skipped
        self.assertIn("NOT CHECKED: ticket 5: KV stage 9", text)                               # outside the rules
        t, notes = sweep_tick.tickets_from_rows({"3": row(4, sub_state="rework"), "4": row(1, closed_by_hand=True)}, None, {"7"})
        self.assertEqual((t["3"]["stage"], t["3"]["events"], t["3"]["entered"], t["4"]["closed_by_hand"], notes), ("4R", [], 1, True, []))
        self.assertTrue(sweep_tick.tickets_from_rows({"7": row(1)}, None, {"7"})[0]["7"]["closed_by_hand"])

    @staticmethod
    def only_entered_added(diff):
        """Changed lines of a -U0 diff that are NOT the entered-field migration: a removed line must come back as an added line that differs only in its "entered": <value> field."""
        strip = lambda x: re.sub(r', "entered": [^,}]*', "", x)
        old = [x[1:] for x in diff.split("\n") if x.startswith("-") and not x.startswith("---")]
        new = [x[1:] for x in diff.split("\n") if x.startswith("+") and not x.startswith("+++")]
        if len(old) != len(new):
            return old + new
        return [o for o, n in zip(old, new) if o == n or strip(o) != strip(n) or '"entered"' not in n]

    def test_the_entered_guard_ignores_only_the_entered_field(self):
        mk = lambda o, n: "--- a/f\n+++ b/f\n@@ -1 +1 @@\n-%s\n+%s\n" % (o, n)
        ok = mk('    return {"stage": s, "entered": None, **kw}', '    return {"stage": s, "entered": 0, **kw}')
        self.assertEqual(self.only_entered_added(ok), [])
        added = mk('    return {"stage": s, **kw}', '    return {"stage": s, "entered": 1, **kw}')
        self.assertEqual(self.only_entered_added(added), [])
        self.assertNotEqual(self.only_entered_added(mk('    x = 1  # entered', '    x = 2  # entered')), [])      # a different change on a line that mentions entered still fails
        self.assertNotEqual(self.only_entered_added(mk('    assertEqual(a, 1)', '    assertEqual(a, 2)')), [])
        self.assertNotEqual(self.only_entered_added(mk('    return {"stage": s, "entered": None}', '    return {"stage": t, "entered": 0}')), [])      # the entered field changes AND something else does
        self.assertNotEqual(self.only_entered_added("--- a/f\n+++ b/f\n@@ -1 +1,0 @@\n-    keep()\n"), [])      # a removed line with no counterpart

    def test_runner_and_rules_unchanged_and_doc_exists(self):
        env = dict(os.environ, GIT_CONFIG_COUNT="0")
        have = subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/main"], cwd=ROOT, env=env, capture_output=True).returncode == 0
        compared = []
        for f in ("engine/tests/test_p2_sweep_runner.py",):      # row 2134 changed engine/rules/sweep.json (stage 5 hour 0 gather)
            r = subprocess.run(["git", "diff", "-U0", "origin/main", "--", f], cwd=ROOT, env=env, capture_output=True, text=True)
            if r.returncode == 128 or not have:
                continue      # no origin/main ref here (CI checkout): the runner files cannot be compared
            self.assertEqual(r.returncode, 0, f)
            self.assertEqual(self.only_entered_added(r.stdout), [], f)      # row 2233: only a line that adds or changes the entered field of a fixture row is allowed to differ
            compared.append(f)
        self.assertEqual(len(compared), 1 if have else 0)      # every runner file was compared when the ref exists
        doc = (ROOT / "docs" / "sweep-tick-install.md").read_text()
        for word in ("What one run does", "State folder", "Install", "Shadow phase", "live command", "Exit codes", "NOT CHECKED"):
            self.assertIn(word, doc)
        self.assertEqual(doc.count("a person rules the switch to live"), 1)
        self.assertIn("EXPECTED shadow result", doc)


class Volume(Base):
    def test_a_negative_entered_is_not_checked_and_the_output_is_bounded(self):
        t, notes = sweep_tick.tickets_from_rows({"1": row(0, entered=-5), "2": row(0, entered=0), "3": row(0, entered=True)}, require_entered=True)
        self.assertEqual((sorted(t), t["2"]["entered"], len(notes)), (["2"], 0, 2))      # row 2233: a row with a bad entered is NOT CHECKED, no ticket
        rows = {str(i): row(0, entered=NOW) for i in range(1, 501)}
        self.assertEqual(self.go(rows), 2)
        self.assertLess(len(self.lines), 120)
        self.assertIn("and 450 more sweep lines not shown (--verbose prints them)", self.lines)
        self.assertIn("and 450 more NOT CHECKED lines not shown (--verbose prints them)", self.lines)
        self.assertIn("500 x NOT CHECKED: ticket T: no verdict for intake_clean: no --bodies file, so (b) the live five-item hash is not compared; no --board-json file, so (c) the stage is not compared with the board (and 1 more)", self.lines)
        self.assertTrue(self.lines[-1].startswith("sweep tick visits=500 "))


    def test_read_failed_and_outside_the_rules_lines_are_bounded_too(self):
        Path(self.sd, "issue-comments.json").write_text('{"written": %d}' % NOW)      # row 2134: the stored comments copy is present
        rows = {str(i): row(9) for i in range(1, 301)}
        rows.update({str(i): row(2, sub_state="hold") for i in range(301, 601)})
        kv = Stub(rows)
        kv.failed_lines = lambda: ["NOT CHECKED: read of ticket %d failed: Boom" % i for i in range(1000, 1200)]
        self.assertEqual(self.go(None, kv=kv), 2)
        self.assertLess(len(self.lines), 120)
        self.assertIn("and 150 more read-failed lines not shown (--verbose prints them)", self.lines)
        self.assertIn("and 550 more outside-the-rules lines not shown (--verbose prints them)", self.lines)
        self.assertIn("200 x NOT CHECKED: read of ticket T failed: Boom", self.lines)
        self.assertIn("300 x NOT CHECKED: ticket T: KV stage 9 is not in 0..6", self.lines)       # no reason lost
        self.assertIn("300 x NOT CHECKED: ticket T: KV stage 2 with sub_state 'hold' is not in the stage rules", self.lines)
        self.assertTrue(self.lines[-1].startswith("sweep tick visits=0 ") and "not_checked=800 " in self.lines[-1])
        self.lines.clear()
        self.go(None, "--verbose", kv=kv)
        self.assertEqual(len(self.lines), 200 + 600 + 1 + 1)      # +1: the line 'no refs copy at <path>' (row 2129)


class Apply(Base):
    rows = {"1": row(2), "2": row(2)}
    ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}], "2": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}]}

    def test_apply_needs_state_and_writes_only_through_guard_once(self):
        rc = self.go(self.rows, "--apply", gather=read, verify=good, events=self.ev)
        self.assertEqual((rc, self.lines, self.kv.guard.calls), (2, ["NOT CHECKED: --apply needs --state"], []))
        st = os.path.join(self.sd, "state.json")
        self.lines.clear()
        old = sweep_tick.ALLOWED
        sweep_tick.ALLOWED = frozenset({"act:baseline"})
        self.addCleanup(setattr, sweep_tick, "ALLOWED", old)
        rc = self.go(self.rows, "--apply", "--state", st, gather=read, verify=good, events=self.ev)
        self.assertEqual(rc, 2)                                                                # the log item is not allowed: NOT CHECKED
        self.assertEqual(sorted(c[0] for c in self.kv.guard.calls), ["1", "2"])                # one guard call per allowed write
        key, new, kw = self.kv.guard.calls[0]
        self.assertEqual((kw["mode"], kw["last"], kw["old"], kw["by"], kw["cmd"]), ("update", 1, self.rows["1"], "sweep-tick", "sweep-tick 1:0:baseline"))
        self.assertEqual(new, {**self.rows["1"], "sweep": {"kind": "act", "name": "baseline", "hour": 0}})      # only the one marker field differs
        self.assertNotIn("sweep", self.rows["1"])
        self.assertFalse(any("log:" in k or "fail" in k for k in json.loads(Path(st).read_text())))          # the log and fail items are not written
        self.assertTrue(any("not an allowed write" in ln for ln in self.lines))
        self.assertIn("shadow=False", self.lines[-1])
        self.assertEqual(sorted(json.loads(Path(st).read_text())), ["1:0:baseline", "2:0:baseline"])
        n = len(self.kv.guard.calls)
        self.go(None, "--apply", "--state", st, kv=self.kv, gather=read, verify=good, events=self.ev)
        self.assertEqual(len(self.kv.guard.calls), n)                                           # the same key is not written again

    def test_kill_switch_forces_dry_even_with_apply(self):
        st = os.path.join(self.sd, "state.json")
        old = sweep_tick.ALLOWED
        sweep_tick.ALLOWED = frozenset({"act:baseline"})
        self.addCleanup(setattr, sweep_tick, "ALLOWED", old)
        for how in ("file", "env"):
            self.lines.clear()
            env = {}
            if how == "file":
                Path(self.sd, "sweep-tick.off").write_text("")
            else:
                os.remove(os.path.join(self.sd, "sweep-tick.off"))
                env = {"BIFROST_SWEEP_OFF": "1"}
            rc = self.go(self.rows, "--apply", "--state", st, gather=read, verify=good, events=self.ev, env=env)
            self.assertIn("sweep tick: kill switch set, dry", self.lines)
            self.assertIn("shadow=True", self.lines[-1])
            self.assertEqual((rc, self.kv.guard.calls), (0, []))


    def test_kill_switch_is_read_first_so_no_state_file_is_created(self):
        st = os.path.join(self.sd, "new-state.json")
        Path(self.sd, "sweep-tick.off").write_text("")
        rc = self.go(self.rows, "--apply", "--state", st, gather=read, verify=good, events=self.ev)
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(st))
        self.assertEqual(self.kv.guard.calls, [])
        self.lines.clear()
        self.assertEqual(self.go(self.rows, "--apply", gather=read, verify=good, events=self.ev), 0)      # kill switch before the --state check
        self.assertIn("sweep tick: kill switch set, dry", self.lines)
        self.assertEqual(sorted(os.listdir(self.sd)), ["closed-by-hand.jsonl", "sweep-tick.lock", "sweep-tick.off"])             # the lock file is made by flock
        os.remove(os.path.join(self.sd, "sweep-tick.off"))
        held = open(os.path.join(self.sd, "sweep-tick.lock"), "a")
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(held.close)
        self.assertEqual(self.go(self.rows, "--apply", "--state", st, events=self.ev), 0)           # lock held: nothing done
        self.assertFalse(os.path.exists(st))                                                         # the state file is made after the lock


class Lock(Base):
    def test_a_held_lock_does_nothing_and_exits_0(self):
        held = open(os.path.join(self.sd, "sweep-tick.lock"), "a")
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(held.close)
        opened = []
        rc = sweep_tick.main(["--state-dir", self.sd], opener=lambda by: opened.append(by), out=self.lines.append)
        self.assertEqual((rc, opened, self.lines), (0, [], ["sweep-tick busy: another run holds the lock, nothing done"]))


class Cron(Base):
    def test_print_cron_prints_two_lines_and_never_carries_apply(self):
        opened = []
        rc = sweep_tick.main(["--print-cron", "--state-dir", "/s", "--checkout", "/c", "--apply", "--state", "/s/x.json"], opener=lambda by: opened.append(by), out=self.lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.lines), 2)
        self.assertEqual(self.lines[0], "# once, by hand, before installing the line below: mkdir -p /s/logs")
        self.assertEqual(self.lines[1], "17 * * * * flock -n /s/sweep-tick.cron.lock python3 /c/tools/sweep_tick.py --state-dir /s --events /s/sweep-events.json >> /s/logs/sweep-tick.out 2>&1")
        self.assertNotIn("--apply", self.lines[1])
        self.assertEqual((opened, os.listdir(self.sd)), ([], ["closed-by-hand.jsonl"]))
        self.lines.clear()
        sweep_tick.main(["--print-cron", "--state-dir", "/s", "--checkout", "/c", "--events", "/e/ev.json"], out=self.lines.append)
        self.assertIn("--state-dir /s --events /e/ev.json >> ", self.lines[1])

    def test_print_cron_carries_cut_and_repo_only_when_given(self):
        head = "17 * * * * flock -n /s/sweep-tick.cron.lock python3 /c/tools/sweep_tick.py --state-dir /s --events /s/sweep-events.json"
        tail = " >> /s/logs/sweep-tick.out 2>&1"
        base = ["--print-cron", "--state-dir", "/s", "--checkout", "/c"]
        sweep_tick.main(base + ["--cut", "/s/cut.json", "--repo", "/r"], out=self.lines.append)
        self.assertEqual(self.lines[1], head + " --cut /s/cut.json --repo /r" + tail)
        self.lines.clear()
        sweep_tick.main(base + ["--cut", "/s/cut.json"], out=self.lines.append)
        self.assertEqual(self.lines[1], head + " --cut /s/cut.json" + tail)
        self.lines.clear()
        sweep_tick.main(base, out=self.lines.append)
        self.assertEqual(self.lines[1], head + tail)
        self.assertNotIn("--cut", self.lines[1])
        self.assertNotIn("--repo", self.lines[1])


class Skip(Base):
    def test_a_raising_gather_skips_that_ticket_not_the_run(self):
        def g(name, ticket):
            if ticket == "1":
                raise RuntimeError("boom")
            return {"x": 1}
        rows = {"1": row(0, entered=NOW), "2": row(0, entered=NOW)}
        rc = self.go(rows, gather=g, verify=good)
        self.assertEqual(rc, 2)
        self.assertIn("sweep 2 stage 0 hour 0 rung intake_check pass", self.lines)
        self.assertIn("NOT CHECKED: ticket 1: gather raised RuntimeError", self.lines)
        self.assertIn("sweep 1 stage 0 hour 0 rung intake_check not checked", self.lines)
        self.lines.clear()
        self.go(rows, gather=read, verify=lambda n, t, d: 1 / 0 if t == "1" else True)
        self.assertIn("NOT CHECKED: ticket 1: verify raised ZeroDivisionError", self.lines)
        self.assertIn("sweep 2 stage 0 hour 0 rung intake_check pass", self.lines)

    def test_a_failing_guard_write_for_one_ticket_is_listed_and_the_other_is_written(self):
        old = sweep_tick.ALLOWED
        sweep_tick.ALLOWED = frozenset({"act:baseline", "log:BUILD_PROGRESS_MEASURED"})
        self.addCleanup(setattr, sweep_tick, "ALLOWED", old)
        kv = Stub({"1": row(2), "2": row(2)})
        real = kv.guard.write

        async def w(bucket, key, new, **kw):
            if key == "1":
                raise RuntimeError("refused: wrong last sequence")
            return await real(bucket, key, new, **kw)
        kv.guard.write = w
        ev = {t: [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}] for t in ("1", "2")}
        rc = self.go(None, "--apply", "--state", os.path.join(self.sd, "s.json"), kv=kv, gather=read, verify=good, events=ev)
        self.assertEqual(rc, 2)
        self.assertTrue(any("ticket 1: write" in ln and "refused" in ln for ln in self.lines))
        self.assertEqual([c[0] for c in kv.guard.calls], ["2", "2"])
        self.assertEqual(sorted(json.loads(Path(self.sd, "s.json").read_text())), ["2:0:BUILD_PROGRESS_MEASURED", "2:0:baseline"])
        self.assertFalse(any(k.startswith("1:") for k in json.loads(Path(self.sd, "s.json").read_text())))      # a failed write is not remembered as done


def put(path, text):
    Path(path).write_text(text if isinstance(text, str) else json.dumps(text))
    return path


class Events(Base):
    """AP1, AP2, AP3 and AP6 with the --events FILE the caller makes: the stage 1 to 5 clocks."""
    def ev_file(self, evs):
        return put(os.path.join(self.sd, "ev.json"), evs)

    def test_ap1_a_stage_3_row_with_an_old_event_gives_the_item(self):
        f = self.ev_file([{"ticket": "1", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 3 * H, "entered": NOW - 3 * H, "written": NOW - 3 * H}, {"ticket": 2, "event": "BUILD_EXIT_CHECKED", "ts": NOW - 3 * H, "entered": NOW - 3 * H, "written": NOW - 3 * H}])
        rc = self.go({"1": row(3), "2": row(3), "3": row(3)}, "--events", f, gather=read, verify=lambda n, t, d: False)
        self.assertEqual(self.lines[:2], ["sweep 1 stage 3 hour 3 rung checks fail", "sweep 2 stage 3 hour 3 rung checks fail"])
        self.assertIn("NOT CHECKED: ticket 3: no stage clock start for stage 3", self.lines)      # a row with no event
        self.assertEqual(rc, 2)
        self.assertEqual(self.lines[-1], "sweep tick visits=3 waiting=0 pass=0 fail=2 not_checked=1 would_write=2 shadow=True")
        self.assertEqual(self.kv.guard.calls, [])

    def test_ap2_no_events_file_or_a_bad_one_is_not_checked_never_pass(self):
        rows = {"1": row(3)}
        for args, why in (([], None), (["--events", os.path.join(self.sd, "nope.json")], "missing")):
            self.lines.clear()
            self.assertEqual(self.go(rows, *args, gather=read, verify=good), 2)
            self.assertIn("NOT CHECKED: ticket 1: no stage clock start for stage 3", self.lines)
            self.assertFalse(any(" pass" in ln and ln.startswith("sweep 1") for ln in self.lines))
            if why:
                self.assertTrue(any(ln.endswith(": " + why) and ln.startswith("NOT CHECKED: --events") for ln in self.lines), self.lines)
        for text, why in (("{}", "not a json list"), ("xx", "not readable json"), ("[1, {\"ticket\": \"1\", \"event\": \"BUILD_EXIT_CHECKED\", \"ts\": -1, \"entered\": 1, \"written\": 1}]", "2 events skipped")):
            self.lines.clear()
            rc = self.go(rows, "--events", self.ev_file(text), gather=read, verify=good)
            self.assertEqual(rc, 2)
            self.assertTrue(any(why in ln and ln.startswith("NOT CHECKED: --events") for ln in self.lines), self.lines)
            self.assertIn("NOT CHECKED: ticket 1: no stage clock start for stage 3", self.lines)

    def test_ap2_a_deeply_nested_or_too_big_events_file_is_not_checked_no_traceback(self):
        f = self.ev_file("[" * 3000000)
        self.assertEqual(self.go({"1": row(3)}, "--events", f), 2)
        self.assertTrue(any("too deeply nested" in ln for ln in self.lines), self.lines)
        old = sweep_tick.MAX_EVENTS_BYTES
        sweep_tick.MAX_EVENTS_BYTES = 10
        self.addCleanup(setattr, sweep_tick, "MAX_EVENTS_BYTES", old)
        self.lines.clear()
        self.assertEqual(self.go({"1": row(3)}, "--events", self.ev_file([{"ticket": "1", "event": "BUILD_EXIT_CHECKED", "ts": 1, "entered": 1, "written": 1}])), 2)
        self.assertTrue(any("larger than 10 bytes" in ln for ln in self.lines), self.lines)

    def test_ap2_a_fifo_as_the_events_file_is_not_checked_and_does_not_hang(self):
        fifo = os.path.join(self.sd, "ev.fifo")
        os.mkfifo(fifo)
        res = self.within(lambda: self.go({"1": row(3)}, "--events", fifo))
        self.assertEqual(res, [2])
        self.assertIn("NOT CHECKED: --events %s: not a regular file" % fifo, self.lines)

    def test_ap3_apply_with_an_events_file_writes_once_through_the_guard(self):
        old = sweep_tick.ALLOWED
        sweep_tick.ALLOWED = frozenset({"act:baseline"})
        self.addCleanup(setattr, sweep_tick, "ALLOWED", old)
        f = self.ev_file([{"ticket": "1", "event": "BUILD_ENTRY_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}])
        st = os.path.join(self.sd, "state.json")
        rows = {"1": row(2)}
        self.go(rows, "--events", f, "--apply", "--state", st, gather=read, verify=good)
        self.assertEqual([c[0] for c in self.kv.guard.calls], ["1"])
        self.assertEqual(json.loads(Path(st).read_text()), {"1:0:baseline": True})
        self.go(None, "--events", f, "--apply", "--state", st, kv=self.kv, gather=read, verify=good)
        self.assertEqual(len(self.kv.guard.calls), 1)                                          # once per key


class Raises(Base):
    def test_a_state_file_too_deeply_nested_or_too_big_is_refused_exit_1_no_traceback(self):
        st = put(os.path.join(self.sd, "s.json"), "[" * 3000000)
        self.assertEqual(self.go({}, "--apply", "--state", st), 1)
        self.assertEqual(self.lines, ["REFUSED: --state %s is not a json object file" % st])

    def test_an_opener_or_rows_or_runner_that_raises_is_not_checked_exit_2_no_traceback(self):
        def boom(by):
            raise RuntimeError("x")
        self.assertEqual(sweep_tick.main(["--state-dir", self.sd], opener=boom, out=self.lines.append), 2)
        self.assertEqual(self.lines, ["NOT CHECKED: opening the KV raised RuntimeError"])
        for rows, line in ((RuntimeError("x"), "NOT CHECKED: reading the rows raised RuntimeError"), ([1], "NOT CHECKED: the rows are not a table (list)"), (None, "NOT CHECKED: the rows are not a table (NoneType)")):
            kv = Stub({})
            if isinstance(rows, Exception):
                def r(exc=rows):
                    raise exc
                kv.rows = r
            else:
                kv.rows = lambda v=rows: v
            self.lines.clear()
            self.assertEqual(self.go(None, kv=kv), 2)
            self.assertEqual(self.lines, [line])
        Path(self.sd, "issue-comments.json").write_text('{"written": %d}' % NOW)      # row 2134: the stored comments copy is present
        old = sweep_tick.sweep_runner.run
        self.addCleanup(setattr, sweep_tick.sweep_runner, "run", old)
        for fake in (lambda *a, **k: (_ for _ in ()).throw(ValueError("x")), lambda *a, **k: None, lambda *a, **k: {"items": 1}):
            sweep_tick.sweep_runner.run = fake
            self.lines.clear()
            self.assertEqual(self.go({"1": row(0, entered=NOW)}), 2)
            self.assertEqual(len(self.lines), 2)      # the line 'no refs copy at <path>' (row 2129) and the raise line
            self.assertTrue(self.lines[0].startswith("no refs copy at "), self.lines)
            self.assertTrue(self.lines[1].startswith("NOT CHECKED: the sweep raised "), self.lines)


class Hang(Base):
    def test_a_fifo_as_the_state_file_is_refused_and_does_not_hang(self):
        fifo = os.path.join(self.sd, "s.fifo")
        os.mkfifo(fifo)
        res = self.within(lambda: self.go({}, "--apply", "--state", fifo))
        self.assertEqual((res, self.lines), ([1], ["REFUSED: --state %s is not a json object file" % fifo]))
        self.assertEqual(sweep_tick.read_json(fifo, 100), (None, "not a regular file"))

    def test_rows_that_are_not_objects_are_not_checked_and_counted_and_a_close_that_raises_is_too(self):
        rows = {"1": 5, "2": None, "3": "x", "4": {"stage": 2, "stage_numbering": 2, "entered": 1}}
        self.assertEqual(self.go(rows), 2)
        for t, c in (("1", "int"), ("2", "NoneType"), ("3", "str")):
            self.assertIn("NOT CHECKED: ticket %s: row is not an object (%s)" % (t, c), self.lines)
        self.assertIn("NOT CHECKED: ticket 4: no stage clock start for stage 2", self.lines)
        self.assertIn("not_checked=4 ", self.lines[-1])
        self.lines.clear()
        self.assertEqual(self.go({"1": 5}), 2)                                                 # the only row: still exit 2
        kv = Stub({})

        def bad():
            raise RuntimeError("x")
        kv.close = bad
        self.lines.clear()
        self.assertEqual(self.go(None, kv=kv), 2)
        self.assertEqual(self.lines[-1], "NOT CHECKED: closing the KV raised RuntimeError")
        self.assertIn("sweep tick visits=0 ", self.lines[-2])


class Rows(Base):
    def test_a_huge_int_stage_is_not_checked_for_that_ticket_only_and_the_writer_refuses_a_fifo(self):
        rows = {"1": row(10 ** 5000), "2": row(0, entered=NOW)}
        self.assertEqual(self.go(rows, gather=read, verify=good), 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: ") and "ticket 1" in ln for ln in self.lines), self.lines)
        self.assertIn("sweep 2 stage 0 hour 0 rung intake_check pass", self.lines)
        fifo = os.path.join(self.sd, "w.fifo")
        os.mkfifo(fifo)
        def go():
            try:
                sweep_tick.Writer(Stub({}), fifo, {})
            except ValueError as e:
                return str(e)
        res = self.within(go)
        self.assertEqual(res, ["--state file not read: not a regular file"])


class Exit(Base):
    _lock = staticmethod(sweep_tick.lock)

    def test_exit_codes_0_1_2(self):
        self.assertEqual(self.go({}), 0)                                                       # nothing in scope
        self.assertEqual(self.go({"1": row(0, entered=NOW)}, gather=read, verify=good), 0)
        self.assertEqual(self.go({"1": row(0, entered=NOW)}), 2)                                # an unread gather
        self.assertEqual(sweep_tick.main(["--state-dir", os.path.join(self.sd, "nope")], out=self.lines.append), 1)
        self.assertEqual(sweep_tick.main([], out=self.lines.append), 1)
        bad = os.path.join(self.sd, "bad.json")
        Path(bad).write_text("[1]")
        self.assertEqual(self.go({}, "--apply", "--state", bad), 1)
        self.assertEqual(self.go({}, "--apply"), 2)
        self.assertTrue(any(ln.startswith("REFUSED: --state-dir") for ln in self.lines))

    def test_a_state_dir_that_cannot_be_written_is_not_checked_exit_2_not_a_traceback(self):
        f = os.path.join(self.sd, "afile")
        Path(f).write_text("")
        self.assertEqual(sweep_tick.main(["--state-dir", f], out=self.lines.append), 1)             # a file is not a folder: REFUSED
        opened = []

        def run(*args, **kw):
            self.lines.clear()
            return sweep_tick.main(["--state-dir", *args], opener=lambda by: opened.append(by), out=self.lines.append, **kw)
        d = os.path.join(self.sd, "d")
        os.makedirs(os.path.join(d, "sweep-tick.lock"))      # a directory at the lock path fails for root too
        lp = os.path.join(d, "sweep-tick.lock")
        self.assertEqual((run(d), self.lines), (2, ["NOT CHECKED: %s is not a regular file (nothing done)" % lp]))
        sweep_tick.lock = lambda sd: (_ for _ in ()).throw(PermissionError("x"))
        self.addCleanup(setattr, sweep_tick, "lock", self._lock)
        self.assertEqual((run(self.sd), self.lines), (2, ["NOT CHECKED: cannot take the lock in %s: PermissionError (nothing done)" % self.sd]))
        sweep_tick.lock = self._lock
        self.assertEqual(run(self.sd, "--apply", "--state", os.path.join(self.sd, "no", "s.json")), 2)      # a state file that cannot be created
        self.assertTrue(self.lines[0].startswith("NOT CHECKED: --state"), self.lines)
        self.assertEqual(opened, [])

    def test_a_fifo_at_the_lock_path_is_not_checked_and_does_not_hang(self):
        os.mkfifo(os.path.join(self.sd, "sweep-tick.lock"))
        res = self.within(lambda: self.go({}))
        self.assertEqual((res, len(self.lines)), ([2], 1))
        self.assertTrue(self.lines[0].endswith("sweep-tick.lock is not a regular file (nothing done)"))

    def test_unreachable_kv_is_exit_2_with_no_fallback(self):
        rc = sweep_tick.main(["--state-dir", self.sd], opener=lambda by: None, out=self.lines.append)
        self.assertEqual((rc, self.lines), (2, []))
        src = (ROOT / "tools" / "sweep_tick.py").read_text()
        for word in ("FakeKV", "dume", "urllib", "requests"):
            self.assertNotIn(word, src.lower() if word.islower() else src)
        old = kv_ledger.open_live

        def nope(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        kv_ledger.open_live = nope
        self.addCleanup(setattr, kv_ledger, "open_live", old)
        self.assertEqual(sweep_tick.main(["--state-dir", self.sd], out=self.lines.append), 2)


if __name__ == "__main__":
    unittest.main()
