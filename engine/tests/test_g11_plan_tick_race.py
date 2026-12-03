"""Row 2046 (G11) hostile-review fixes: one read of the plan file, an 'apply started' log line before the first write, an anchored plan tag, and pins for survivors. Helpers are in test_g11_plan_tick.py."""
import hashlib
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_g11_plan_tick import Base, CLEAN, REFUSED_APPLY, hint, ledger, row, slurp, tool  # noqa: E402

ROWS = {"10": row(1), "20": row(0)}
PLAN = {"10": hint(), "20": hint()}
OTHER = "b" * 64


def failing_append(fail):
    """append_log that fails for the entries where fail(entry) is true"""
    real = tool().append_log
    return lambda p, e: False if fail(e) else real(p, e)


def tagged(sha):
    return json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": "x plan=" + sha}, sort_keys=True)


class HashedBytes(Base):
    PLAN_B = {"10": hint(), "20": hint(["10"])}

    def sha_a(self):
        with open(self.plan, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def spy(self, swap_second):
        """records the flock calls and each clean_dry_runs call (sha asked for, answer) in order; swap_second: the 2nd read_plan returns the bytes of plan B"""
        events, real_c, real_r, real_f = [], tool().clean_dry_runs, tool().read_plan, tool().fcntl.flock
        reads = []

        def clean(path, sha=None):
            r = real_c(path, sha)
            events.append(("gate", sha, r))
            return r

        def read(path):
            reads.append(path)
            if swap_second and len(reads) == 2:
                return json.dumps(self.PLAN_B).encode()
            return real_r(path)

        def flock(fd, how):
            events.append(("lock",))
            return real_f(fd, how)
        return events, mock.patch.multiple(tool(), clean_dry_runs=clean, read_plan=read), mock.patch.object(tool().fcntl, "flock", flock)

    def test_apply_is_refused_in_the_lock_when_the_bytes_in_hand_are_not_the_plan_the_dry_runs_were_for(self):
        self.put_plan(PLAN)      # A: on disk, and what the 3 dry runs were for
        sha_a = self.sha_a()
        self.put_log([tagged(sha_a)] * 3)
        events, m1, m2 = self.spy(True)      # the 2nd read (in the lock) returns B
        with m1, m2:
            code, out, g, b = self.run_tool(ROWS, None, apply=True)
        self.assertEqual((code, out, g.calls), (2, [REFUSED_APPLY], []))
        self.assertEqual(b.updates, [])
        # the first gate passed for A, the lock was taken, and only then the gate refused (a refusal at the first gate would not show this)
        self.assertEqual(events[0], ("gate", sha_a, True))
        self.assertEqual(events[1], ("lock",))
        self.assertEqual(len(events), 3, events)
        self.assertEqual(events[2][0], "gate")
        self.assertFalse(events[2][2])
        self.assertNotEqual(events[2][1], sha_a)
        self.assertEqual(events[2][1], hashlib.sha256(json.dumps(self.PLAN_B).encode()).hexdigest())

    def test_positive_control_same_bytes_and_a_matching_tag_go_through_and_write(self):
        self.put_plan(PLAN)
        sha_a = self.sha_a()
        self.put_log([tagged(sha_a)] * 3)
        events, m1, m2 = self.spy(False)
        with m1, m2:
            code, out, g, b = self.run_tool(ROWS, None, apply=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(g.calls), 2)
        self.assertEqual([e for e in events if e[0] == "gate"], [("gate", sha_a, True), ("gate", sha_a, True)])
        self.assertEqual(self.log_entries()[-1]["summary"].rsplit(" plan=", 1)[1], sha_a)


DIRTY = json.dumps({"mode": "dry", "rc": 2, "summary": "x"})


class LogTail(Base):
    def put_raw(self, text):
        with open(self.log_path(), "w") as f:
            f.write(text)

    def test_a_first_line_cut_by_the_tail_is_dropped(self):
        clean = '{"mode": "dry", "rc": 0, "summary": "x"}'
        head = "Z" + clean + "\n"      # cut one byte in, the rest of the line is valid json and clean
        tail = clean + "\n" + clean + "\n"
        self.put_raw(head + tail)
        with mock.patch.object(tool(), "LOG_TAIL_BYTES", len(head) - 1 + len(tail)):
            self.assertFalse(tool().clean_dry_runs(self.log_path()))      # 1 cut line (dropped) + 2 whole
        with mock.patch.object(tool(), "LOG_TAIL_BYTES", len(head) + len(tail)):
            self.assertFalse(tool().clean_dry_runs(self.log_path()))      # the first line is whole but not json
        self.put_raw(clean + "\n" + tail)
        with mock.patch.object(tool(), "LOG_TAIL_BYTES", len(clean + "\n" + tail)):
            self.assertTrue(tool().clean_dry_runs(self.log_path()))      # the window starts at the file start: nothing is dropped

    def test_two_mib_of_valid_dirty_lines_before_3_clean_lines_is_clean(self):
        n = (2 << 20) // (len(DIRTY) + 1) + 1
        self.put_raw((DIRTY + "\n") * n + "".join(CLEAN + "\n" for _ in range(3)))
        self.assertGreater(os.path.getsize(self.log_path()), 2 << 20)
        self.assertTrue(tool().clean_dry_runs(self.log_path()))

    def test_a_dirty_line_just_before_the_last_3_is_ignored_and_an_old_one_outside_the_window_too(self):
        c, d = len(CLEAN) + 1, len(DIRTY) + 1
        self.put_raw(CLEAN + "\n" + DIRTY + "\n" + "".join(CLEAN + "\n" for _ in range(3)))
        with mock.patch.object(tool(), "LOG_TAIL_BYTES", 3 * c + d + 3):      # the dirty line is whole inside the window, a cut piece of the first line is dropped
            self.assertTrue(tool().clean_dry_runs(self.log_path()))
        self.put_raw(DIRTY + "\n" + "".join(CLEAN + "\n" for _ in range(3)))
        with mock.patch.object(tool(), "LOG_TAIL_BYTES", 3 * c + 3):      # the dirty line is cut off the window
            self.assertTrue(tool().clean_dry_runs(self.log_path()))
        self.put_raw("".join(CLEAN + "\n" for _ in range(2)) + DIRTY + "\n" + CLEAN + "\n")
        self.assertFalse(tool().clean_dry_runs(self.log_path()))      # a dirty line among the last 3 is not ignored

    def test_the_read_is_bounded_to_one_mib_and_sees_three_long_lines(self):
        self.put_raw(("J" * 300 + "\n") * 10000 + "".join(json.dumps({"mode": "dry", "rc": 0, "summary": "y" * 480}) + "\n" for _ in range(3)))
        self.assertGreater(os.path.getsize(self.log_path()), 2 << 20)
        self.assertEqual(tool().LOG_TAIL_BYTES, 1 << 20)
        reads, real = [], os.fdopen

        class Spy:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                self.f.__enter__()
                return self

            def __exit__(self, *a):
                return self.f.__exit__(*a)

            def seek(self, *a):
                reads.append(("seek",) + a)
                return self.f.seek(*a)

            def read(self, *a):
                data = self.f.read(*a)
                reads.append(("read",) + a + (len(data),))
                return data
        with mock.patch.object(tool().os, "fdopen", lambda fd, mode="r", *a, **k: Spy(real(fd, mode, *a, **k))):
            self.assertTrue(tool().clean_dry_runs(self.log_path()))      # 3 lines of about 500 bytes: a 1 KiB window would see 2
        self.assertEqual([r[0] for r in reads], ["seek", "read"], reads)
        self.assertEqual(reads[0][1], os.path.getsize(self.log_path()) - (1 << 20))
        self.assertEqual(reads[1][1], 1 << 20)
        self.assertLessEqual(reads[1][2], 1 << 20)

    def test_rc_false_and_rc_float_zero_are_not_clean(self):
        for rc in ("false", "0.0", "null", '"0"'):
            line = '{"mode": "dry", "rc": %s, "summary": "x"}' % rc
            for lines in ([CLEAN, CLEAN, line], [line, CLEAN, CLEAN], [CLEAN, line, CLEAN]):
                self.put_log(lines)
                self.assertFalse(tool().clean_dry_runs(self.log_path()), (rc, lines))
        self.put_log([CLEAN, CLEAN, '{"mode": "dry", "rc": 0, "summary": "x"}'])
        self.assertTrue(tool().clean_dry_runs(self.log_path()))


class LockFile(Base):
    def test_lock_file_that_cannot_be_opened_is_not_checked_exit_2_no_write(self):
        self.put_log([CLEAN] * 3)
        os.mkdir(os.path.join(self.sd, "plan-tick.lock"))      # a directory cannot be opened read-write
        before = slurp(self.log_path())
        code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(out, ["NOT CHECKED: plan_tick did not run (lock file cannot be opened)"])
        self.assertEqual((g.calls, b.updates), ([], []))
        self.assertEqual(slurp(self.log_path()), before)


    def test_stop_file_beats_a_lock_file_that_cannot_be_opened_exit_0_one_stopped_line(self):
        open(self.stop_path(), "w").close()
        os.mkdir(os.path.join(self.sd, "plan-tick.lock"))
        self.put_log([CLEAN] * 3)
        code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(out), 1, out)
        self.assertIn("stopped", out[0])
        self.assertEqual((g.calls, b.updates), ([], []))
        self.assertEqual([e["mode"] for e in self.log_entries()[3:]], ["stopped"])


class ApplyStarted(Base):
    def test_started_line_is_logged_before_the_first_write(self):
        self.put_log([CLEAN] * 3)
        kv = ledger(ROWS)
        seen, real = [], tool().append_log

        def spy(p, e):
            seen.append((e["mode"], e["rc"], len(kv[1].calls)))
            return real(p, e)
        with mock.patch.object(tool(), "append_log", spy):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True, kv=kv)
        self.assertEqual(code, 0, out)
        self.assertEqual(seen[0], ("apply", 2, 0))      # rc 2, no write yet
        self.assertEqual(seen[-1], ("apply", 0, 2))

    def test_started_line_that_cannot_be_written_stops_with_no_write(self):
        self.put_log([CLEAN] * 3)
        with mock.patch.object(tool(), "append_log", failing_append(lambda e: e["mode"] == "apply")):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(g.calls, [])
        self.assertTrue(any(x.startswith("NOT CHECKED: run log") for x in out), out)

    def test_failed_final_log_line_exit_2_and_a_second_apply_is_refused(self):
        self.put_log([CLEAN] * 3)
        with mock.patch.object(tool(), "append_log", failing_append(lambda e: e["mode"] == "apply" and e["rc"] == 0)):
            code, out, g, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(len(g.calls), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log") for x in out), out)
        code, out, g2, b = self.run_tool(ROWS, PLAN, apply=True)
        self.assertEqual((code, out, g2.calls), (2, [REFUSED_APPLY], []))


class PlanTag(Base):
    def clean(self, summary):
        self.put_log([json.dumps({"ts": "t", "mode": "dry", "rc": 0, "summary": summary})] * 3)
        return tool().clean_dry_runs(self.log_path(), "a" * 64)

    def test_a_tag_must_end_the_summary_and_follow_a_space(self):
        self.assertFalse(self.clean("x plan=" + OTHER))      # a real tag of another plan
        self.assertFalse(self.clean("x plan=%s tail" % OTHER))      # a malformed tag is never a legacy line
        self.assertFalse(self.clean("xplan=" + OTHER))
        self.assertFalse(self.clean("x plan=%s\n" % OTHER))      # $ would match before a final newline


class Pins(Base):
    def test_dangling_symlink_stop_file_stops_the_run(self):
        os.symlink(os.path.join(self.dir, "nowhere"), self.stop_path())
        code, out, g, b = self.run_tool(ROWS, PLAN)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.log_entries()[-1]["mode"], "stopped")

    def test_dry_run_crash_logs_rc_2(self):
        with mock.patch.object(tool(), "run", side_effect=RuntimeError("x")):
            code, out, g, b = self.run_tool(ROWS, PLAN)
        self.assertEqual(code, 2)
        e = self.log_entries()[-1]
        self.assertEqual((e["mode"], e["rc"]), ("dry", 2))

    def test_plan_of_max_plus_one_bytes_is_refused(self):
        with open(self.plan, "wb") as f:
            f.write(b" " * (tool().MAX_PLAN + 1))
        code, out, g, b = self.run_tool(ROWS, None)
        self.assertEqual(code, 2)
        self.assertTrue(out[0].startswith("REFUSED: plan file is over"), out)

    def test_same_file_spelled_two_ways_lands_in_two_groups(self):
        self.put_log([CLEAN] * 3)
        code, out, g, b = self.run_tool(ROWS, {"10": hint(files=["./a"]), "20": hint(files=["a"])}, apply=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(c["new"]["parallel_group"] for c in g.calls), [1, 2])


if __name__ == "__main__":
    unittest.main()
