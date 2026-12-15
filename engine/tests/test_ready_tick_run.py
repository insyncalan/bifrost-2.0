"""Plan row 1912 (G11): tools/ready_tick_run.py, the scheduled caller of tools/ready_fix_tick.py. The runner, the clock and the state folder are injected fakes; nothing real is started."""
import datetime
import fcntl
import io
import json
import multiprocessing
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import ready_tick_run  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 1, 9, 7, tzinfo=DUBAI)
SUMMARY = "ready_fix_tick dry-run fix=on jobs=1 moves=0 fixes=0 writes=0 held=0 not_checked=0 kv_not_checked=0"
FRESH = NOW.strftime("%Y-%m-%d %H:%M")     # row 2184: a clean dry line needs a ts under 30 minutes old and the summary with not_checked=0
APPLY_FLAGS = ["--status-field", "7"]      # row 2184: --apply needs the status field and the two board files


class FakeRunner:
    def __init__(self, rc=0, text=SUMMARY, exc=None):
        self.rc, self.text, self.exc, self.calls = rc, text, exc, []

    def __call__(self, cmd):
        self.calls.append(list(cmd))
        if self.exc:
            raise self.exc
        return self.rc, self.text


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []
        Path(self.sd, "items.json").write_text("[]")
        Path(self.sd, "board-options.json").write_text("{}")

    def p(self, name):
        return os.path.join(self.sd, name)

    def run_it(self, args, runner=None, extra_state=True):
        runner = runner or FakeRunner()
        if "--apply" in args and "--status-field" not in args:
            args = args + APPLY_FLAGS
        argv = (["--state-dir", self.sd] if extra_state else []) + args
        rc = ready_tick_run.main(argv, runner=runner, now=lambda: NOW, out=self.out.append)
        return rc, runner

    def log_lines(self):
        if not os.path.isfile(self.p("ready-tick-runs.jsonl")):
            return []
        return [json.loads(x) for x in Path(self.p("ready-tick-runs.jsonl")).read_text().splitlines()]

    def seed(self, entries):
        Path(self.p("ready-tick-runs.jsonl")).write_text("".join(json.dumps(e) + "\n" for e in entries))

    def clean(self, n=3):
        return [{"ts": FRESH, "mode": "dry", "rc": 0, "summary": SUMMARY}] * n


class Build(Base):
    def test_a_dry_run_builds_the_dry_command(self):
        rc, r = self.run_it([])
        self.assertEqual(rc, 0)
        self.assertEqual(len(r.calls), 1)
        c = r.calls[0]
        self.assertEqual(len(c), 3)
        self.assertEqual(c[1:], ["tools/ready_fix_tick.py", "--kv"])
        for bad in ("--apply", "--state", "--requester"):
            self.assertEqual(c.count(bad), 0)

    def test_a_live_run_builds_the_live_command_with_the_flag(self):
        self.seed(self.clean())
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        self.assertEqual(rc, 0)
        c = r.calls[0]
        self.assertEqual(len(c), 14)
        self.assertEqual(c[1:], ["tools/ready_fix_tick.py", "--kv", "--apply", "--state", self.p("ready-fix-state.json"), "--requester", "jarvis",
                                 "--status-field", "7", "--board-json", self.p("items.json"), "--options", self.p("board-options.json")])
        self.assertEqual(self.log_lines()[-1]["mode"], "apply")


class Guard(Base):
    def test_apply_without_a_requester_is_refused(self):
        self.seed(self.clean())
        for extra in ([], ["--requester", "  "], ["--requester", ""]):
            self.out.clear()
            rc, r = self.run_it(["--apply"] + extra)
            self.assertEqual(rc, 2)
            self.assertEqual(r.calls, [])
            self.assertTrue(self.out[0].startswith("REFUSED: --apply needs --requester"), self.out)
            self.assertFalse(os.path.exists(self.p("ready-tick.lock")))

    def test_apply_needs_three_clean_dry_runs(self):
        d = {"ts": FRESH, "mode": "dry", "rc": 0, "summary": SUMMARY}
        cases = [[], [d, d], [d, dict(d, rc=1), d], [d, d, dict(d, mode="apply")]]
        for entries in cases:
            self.out.clear()
            self.seed(entries)
            rc, r = self.run_it(["--apply", "--requester", "jarvis"])
            self.assertEqual(rc, 2, entries)
            self.assertEqual(len(r.calls), 1)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", r.calls[0])
            self.assertTrue(self.out[0].startswith("REFUSED: --apply needs 3 clean dry runs in a row"), self.out)
        self.out.clear()
        self.seed([dict(d, rc=1), d, d, d])
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(r.calls), 1)

    def test_the_kill_switch_file_stops_the_run(self):
        for args in ([], ["--apply", "--requester", "jarvis"]):
            self.out.clear()
            self.seed(self.clean())
            Path(self.p("ready-tick.stop")).write_text("anything")
            rc, r = self.run_it(args)
            self.assertEqual((rc, r.calls), (0, []))
            self.assertEqual(self.out, ["ready-tick-run stopped: %s is present, nothing run" % self.p("ready-tick.stop")])
            self.assertEqual(self.log_lines()[-1]["mode"], "stopped")
            self.assertEqual(len(self.log_lines()), 4)
            os.remove(self.p("ready-tick.stop"))
            self.seed(self.clean())
            rc, r = self.run_it(args)
            self.assertEqual(len(r.calls), 1)

    def test_an_overlapping_run_is_refused(self):
        self.seed(self.clean(1))
        held = open(self.p("ready-tick.lock"), "a")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rc, r = self.run_it([])
        self.assertEqual((rc, r.calls), (0, []))
        self.assertEqual(self.out, ["ready-tick-run busy: another run holds the lock, nothing done"])
        self.assertEqual(len(self.log_lines()), 1)

    def test_a_missing_state_folder_is_refused(self):
        f = self.p("afile")
        Path(f).write_text("x")
        for target in (f, self.p("nope")):
            self.out.clear()
            r = FakeRunner()
            before = sorted(os.listdir(self.sd))
            rc = ready_tick_run.main(["--state-dir", target], runner=r, now=lambda: NOW, out=self.out.append)
            self.assertEqual(rc, 2)
            self.assertTrue(self.out[0].startswith("REFUSED: --state-dir"))
            self.assertEqual(r.calls, [])
            self.assertEqual(sorted(os.listdir(self.sd)), before)


class Run(Base):
    def test_a_crash_frees_the_lock(self):
        rc, r = self.run_it([], FakeRunner(exc=RuntimeError("boom")))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ready_fix_tick did not run (RuntimeError)", self.out)
        rc, r = self.run_it([])
        self.assertEqual((rc, len(r.calls)), (0, 1))

    def test_a_failed_command_is_not_checked(self):
        for runner in (FakeRunner(exc=OSError("x")), FakeRunner(rc=7), FakeRunner(rc=0, text="hello\nworld")):
            self.out.clear()
            n = len(self.log_lines())
            rc, _ = self.run_it([], runner)
            self.assertEqual(rc, 2)
            self.assertEqual(len([x for x in self.out if x.startswith("NOT CHECKED:")]), 1, self.out)
            ls = self.log_lines()
            self.assertEqual(len(ls), n + 1)
            self.assertEqual(ls[-1]["rc"], 2)

    def test_the_exit_code_and_the_run_line_follow_the_tick(self):
        for code in (0, 1, 2):
            self.out.clear()
            n = len(self.log_lines())
            rc, _ = self.run_it([], FakeRunner(rc=code, text="noise\n" + SUMMARY))
            self.assertEqual(rc, code)
            self.assertIn("ready-tick-run 2026-12-01 09:07 mode=dry rc=%d %s" % (code, SUMMARY), self.out)
            ls = self.log_lines()
            self.assertEqual(len(ls), n + 1)
            self.assertEqual(sorted(ls[-1]), ["mode", "rc", "summary", "ts"])
            self.assertEqual(ls[-1]["rc"], code)


class Cron(Base):
    def test_the_printed_line_is_hourly_and_never_live(self):
        before = sorted(os.listdir(self.sd))
        r = FakeRunner()
        rc = ready_tick_run.main(["--print-cron", "--state-dir", self.sd, "--python", "/py/python", "--checkout", "/co", "--logs-dir", "/lg"], runner=r, now=lambda: NOW, out=self.out.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.out), 2)
        self.assertIn("mkdir -p /lg", self.out[0])
        self.assertEqual(self.out[1], "*/5 * * * * flock -n %s/ready-tick.cron.lock timeout -k 10 1000 /py/python /co/tools/ready_tick_run.py --state-dir %s >> /lg/ready-tick.out 2>&1 || echo \"NOT CHECKED: ready-tick did not run or did not finish (lock held, timeout or error)\" >> /lg/ready-tick.out" % (self.sd, self.sd))
        for ln in self.out:
            self.assertNotIn("--apply", ln)
        self.assertEqual((sorted(os.listdir(self.sd)), r.calls), (before, []))

    def test_print_cron_holds_no_apply_flag(self):
        r = FakeRunner()
        rc = ready_tick_run.main(["--print-cron", "--apply", "--state-dir", self.sd], runner=r, now=lambda: NOW, out=self.out.append)
        self.assertEqual(rc, 2)
        self.assertEqual(self.out, ["REFUSED: --print-cron never takes --apply"])
        self.assertEqual(r.calls, [])


def _bounded(fn, timeout=20):
    def inner(self):
        p = multiprocessing.get_context("fork").Process(target=lambda: fn(self))
        p.start()
        p.join(timeout)
        if p.is_alive():
            p.terminate()
            self.fail("timeout")
        self.assertEqual(p.exitcode, 0)
    return inner


class Hostile(Base):
    def _ok_dry(self):
        rc, r = self.run_it([])
        assert rc in (0, 2) and len(r.calls) <= 1
        return rc, r

    def _apply_refused(self):
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        assert rc == 2 and len(r.calls) <= 1 and not any("--apply" in c for c in r.calls), (rc, self.out)      # row 2346: the dry command may run, an apply never

    def _log(self, data):
        Path(self.p("ready-tick-runs.jsonl")).write_bytes(data)

    def _t_bad_utf8(self):
        self._log(b'\xff\xfe\x80{"mode":"dry"}\n' * 5)
        self._apply_refused()
        self._ok_dry()

    def _t_nesting(self):
        for bad in (b"[" * 100000 + b"\n", b'[{"mode":"dry","rc":0}]\n', b'"x"\n', b"7\n", b"null\n"):
            self._log(bad * 3)
            self._apply_refused()

    def _t_huge_ints(self):
        big = '{"ts":"x","mode":"dry","rc":%s,"summary":"s"}\n' % ("9" * 5000)
        self._log((big * 3).encode())
        self._apply_refused()
        self._log(b'{"mode":"dry","rc":false}\n' * 3)
        self._apply_refused()

    def _t_fifo_log(self):
        os.mkfifo(self.p("ready-tick-runs.jsonl"))
        self._apply_refused()
        rc, r = self.run_it([])
        assert rc == 2, rc

    def _t_dir_log(self):
        os.mkdir(self.p("ready-tick-runs.jsonl"))
        self._apply_refused()
        rc, r = self.run_it([])
        assert rc == 2, rc

    def _t_fifo_lock(self):
        os.mkfifo(self.p("ready-tick.lock"))
        rc, r = self.run_it([])
        assert rc == 2 and r.calls == [], rc

    def _t_dir_stop(self):
        os.mkdir(self.p("ready-tick.stop"))
        rc, r = self.run_it([])
        assert rc == 0 and r.calls == []

    def _t_big_log(self):
        line = json.dumps({"ts": FRESH, "mode": "dry", "rc": 0, "summary": SUMMARY}) + "\n"
        Path(self.p("ready-tick-runs.jsonl")).write_text(line * 2000000)
        rc, r = self.run_it(["--apply", "--requester", "jarvis"])
        assert rc == 0 and len(r.calls) == 1, (rc, self.out)

    def _t_blank_requester(self):
        self._log(self.log_bytes())
        for q in ("", " ", "\t\n"):
            rc, r = self.run_it(["--apply", "--requester", q])
            assert rc == 2 and r.calls == []

    def log_bytes(self):
        return (json.dumps({"ts": FRESH, "mode": "dry", "rc": 0, "summary": SUMMARY}) + "\n").encode() * 3

    test_log_with_invalid_utf8 = _bounded(_t_bad_utf8)
    test_log_with_lists_and_deep_nesting = _bounded(_t_nesting)
    test_log_with_huge_ints_and_bool_rc = _bounded(_t_huge_ints)
    test_fifo_in_place_of_the_log = _bounded(_t_fifo_log, 10)
    test_directory_in_place_of_the_log = _bounded(_t_dir_log)
    test_fifo_in_place_of_the_lock = _bounded(_t_fifo_lock, 10)
    test_directory_in_place_of_the_stop_file = _bounded(_t_dir_stop)
    test_a_two_million_line_log = _bounded(_t_big_log, 60)
    test_blank_requester_variants = _bounded(_t_blank_requester)



class Row2279(Base):
    """row 2279: edge cases the reader found on the heads of #1108 and #1109"""
    def entry(self, summary):
        return {"ts": FRESH, "mode": "dry", "rc": 0, "summary": summary}

    def test_kv_prefixed_not_checked_count_is_not_clean(self):
        now = NOW + datetime.timedelta(minutes=10)
        self.assertFalse(ready_tick_run.fresh_clean(self.entry("ready_fix_tick not_checked=0 kv_not_checked=3"), now))
        self.assertTrue(ready_tick_run.fresh_clean(self.entry("ready_fix_tick not_checked=0 kv_not_checked=0"), now))
        self.assertTrue(ready_tick_run.fresh_clean(self.entry("ready_fix_tick not_checked=0"), now))

    def test_huge_not_checked_value_is_refused_not_a_crash(self):
        huge = self.entry("ready_fix_tick not_checked=" + "9" * 5000)
        self.assertFalse(ready_tick_run.fresh_clean(huge, NOW))
        self.seed([huge] * 3)
        rc, r = self.run_it(["--apply", "--requester", "x"])
        self.assertEqual(rc, 2)
        self.assertEqual(len(r.calls), 1)      # row 2346: the DRY command runs once, never an apply
        self.assertNotIn("--apply", r.calls[0])
        self.assertTrue(self.out[0].startswith("REFUSED: --apply needs 3 clean dry runs in a row"), self.out)

    def test_apply_refuses_status_field_below_1_and_empty_board_files(self):
        for bad in ("0", "-1"):
            self.out.clear(); self.seed(self.clean())
            rc, r = self.run_it(["--apply", "--requester", "x", "--status-field", bad])
            self.assertEqual((rc, r.calls, self.out), (2, [], ["REFUSED: --status-field must be a positive whole number"]), bad)
        self.out.clear()
        Path(self.sd, "items.json").write_text(""); Path(self.sd, "board-options.json").write_text("")
        rc, r = self.run_it(["--apply", "--requester", "x", "--status-field", "7"])
        self.assertEqual((rc, r.calls), (2, []))
        self.assertEqual(self.out, ["NOT CHECKED: --apply cannot move a ticket to Ready, missing --board-json (empty file %s), --options (empty file %s); nothing run" % (self.p("items.json"), self.p("board-options.json"))])
        self.out.clear()
        Path(self.sd, "items.json").write_text("[]"); Path(self.sd, "board-options.json").write_text("{}")
        rc, r = self.run_it(["--apply", "--requester", "x", "--status-field", "7"])
        self.assertEqual((rc, len(r.calls)), (0, 1))

    def test_install_doc_live_command_has_status_field(self):
        text = Path(HERE, "..", "..", "docs", "ready-tick-install.md").read_text()
        self.assertEqual(text.count("python3 tools/ready_tick_run.py --state-dir STATE --apply --requester ID --status-field N"), 1)
        self.assertEqual([x for x in text.splitlines() if x.rstrip().endswith("--apply --requester ID")], [])


if __name__ == "__main__":
    unittest.main()
