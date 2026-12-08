"""Row 2226: tools/controls.py flip (create or remove one named switch file, by and reason logged first) and the archive of the test lines. Every folder is a temporary one; no real switch file and no real controls log is touched."""
import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = 1800000000
LOG = "controls-log.jsonl"


def run(argv, tmp, extra=True):
    import controls
    out = []
    if extra:
        argv = list(argv) + ["--controls", os.path.join(tmp, "c"), "--state-dir", os.path.join(tmp, "s")]
    rc = controls.main(argv, clock=lambda: NOW, out=out.append, env={})
    return rc, out


def lines(tmp):
    p = os.path.join(tmp, "c", LOG)
    return [json.loads(x) for x in open(p).read().splitlines()] if os.path.exists(p) else []


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.tmp = self._t.name
        os.makedirs(os.path.join(self.tmp, "c"))
        os.makedirs(os.path.join(self.tmp, "s"))
        self.addCleanup(self._t.cleanup)

    def tree(self):
        return sorted(os.path.join(r, f) for r, _, fs in os.walk(self.tmp) for f in fs)


class FlipTests(Base):
    def test_flip_logs_one_real_line_before_it_changes_the_file(self):
        f = os.path.join(self.tmp, "c", "sweep.pause")
        rc, out = run(["flip", "sweep.pause", "on", "--by", "lead", "--reason", "hold the sweep", "--apply"], self.tmp)
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.load(open(f)), dict(by="lead", reason="hold the sweep", at=NOW))
        ls = lines(self.tmp)
        self.assertEqual(len(ls), 1)
        e = ls[0]
        self.assertEqual((e["by"], e["ts"], e["cmd"], e["target"], e["before"], e["after"]), ("lead", NOW, "flip", "sweep.pause", "off", "on"))
        self.assertIsInstance(e["ts"], int)
        self.assertEqual(e["reason"], "hold the sweep")
        self.assertNotIn(e["by"], ("X",))
        # the log line exists before the file is created: look at the folder at the moment of the change
        from bifrost import controls
        seen = []
        orig = controls.append_log

        def spy(ctl, entry):
            orig(ctl, entry)
            seen.append(os.path.exists(f))
        controls.append_log = spy
        f = os.path.join(self.tmp, "s", "cut.apply")
        json.dump({}, open(f, "w"))
        try:
            rc2, _ = run(["flip", "cut.apply", "off", "--by", "lead", "--reason", "go", "--apply"], self.tmp)
        finally:
            controls.append_log = orig
        self.assertEqual((rc2, seen, os.path.exists(f)), (0, [True], False))
        ls = lines(self.tmp)
        self.assertEqual(len(ls), 2)
        self.assertEqual((ls[1]["before"], ls[1]["after"], ls[1]["cmd"], ls[1]["target"]), ("on", "off", "flip", "cut.apply"))

    def test_flip_without_by_or_reason_is_refused(self):
        bad = [["--reason", "r"], ["--by", "  ", "--reason", "r"], ["--by", "lead"], ["--by", "lead", "--reason", "   "]]
        for extra in bad:
            rc, out = run(["flip", "sweep.pause", "on", "--apply"] + extra, self.tmp)
            self.assertEqual(rc, 2, extra)
            self.assertTrue(out[0].startswith("REFUSED"), out)
        self.assertEqual(lines(self.tmp), [])
        self.assertEqual(self.tree(), [])

    def test_a_failed_log_write_keeps_the_switch_file_as_it_was(self):
        f = os.path.join(self.tmp, "c", "pickup.pause")
        # (1) a directory in place of the log file
        os.makedirs(os.path.join(self.tmp, "c", LOG))
        rc, out = run(["flip", "pickup.pause", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 2)
        self.assertTrue(out[0].startswith("NOT CHECKED"), out)
        self.assertFalse(os.path.lexists(f))
        os.rmdir(os.path.join(self.tmp, "c", LOG))
        # (2) a read-only folder, with the switch file already on
        f = os.path.join(self.tmp, "s", "cut.apply")
        json.dump({}, open(f, "w"))
        before = open(f).read()
        os.chmod(os.path.join(self.tmp, "c"), stat.S_IRUSR | stat.S_IXUSR)
        self.addCleanup(os.chmod, os.path.join(self.tmp, "c"), 0o700)
        if not os.access(os.path.join(self.tmp, "c"), os.W_OK):      # a user that ignores the mode (root) cannot show this case
            rc, out = run(["flip", "cut.apply", "off", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2)
            self.assertTrue(out[0].startswith("NOT CHECKED"), out)
            self.assertEqual(open(f).read(), before)

    def test_a_failed_change_after_the_log_line_is_reported(self):
        # the switch file cannot be created: the state folder path is a plain file, so makedirs fails after the log line
        os.rmdir(os.path.join(self.tmp, "s"))
        open(os.path.join(self.tmp, "s"), "w").write("x")
        rc, out = run(["flip", "pickup-tick.stop", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertTrue(out[0].startswith("NOT CHECKED"), out)
        ls = lines(self.tmp)
        self.assertEqual(len(ls), 2)
        self.assertEqual(ls[0]["cmd"], "flip")
        self.assertNotEqual(ls[1]["cmd"], ls[0]["cmd"])
        self.assertEqual((ls[1]["by"], ls[1]["ts"]), (ls[0]["by"], ls[0]["ts"]))
        self.assertIn("change failed", json.dumps(ls[1]))
        self.assertIn("nothing was changed", json.dumps(ls[1]))
        self.assertEqual(ls[1]["target"], "pickup-tick.stop")
        self.assertEqual(set(ls[0]), set(ls[1]))

    def test_placeholder_by_names_are_refused(self):
        for by in ("X", "t", " X "):
            rc, out = run(["flip", "sweep.pause", "on", "--by", by, "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2, by)
            self.assertTrue(out[0].startswith("REFUSED"), out)
        self.assertEqual(lines(self.tmp), [])
        self.assertEqual(self.tree(), [])

    def test_hostile_switch_names_are_refused(self):
        names = ["../escape", "", "sweep.pause\n", "a" * 300, "/etc/passwd", "sub/cut.apply"]
        for n in names:
            rc, out = run(["flip", n, "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2, repr(n))
            self.assertTrue(out[0].startswith("REFUSED"), out)
        # a symlink in place of a listed file
        outside = os.path.join(self.tmp, "outside")
        open(outside, "w").write("keep")
        os.symlink(outside, os.path.join(self.tmp, "c", "sweep.pause"))
        for onoff in ("on", "off"):
            rc, out = run(["flip", "sweep.pause", onoff, "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2, onoff)
            self.assertTrue(out[0].startswith("REFUSED"), out)
        self.assertEqual(open(outside).read(), "keep")
        self.assertTrue(os.path.islink(os.path.join(self.tmp, "c", "sweep.pause")))
        self.assertEqual(lines(self.tmp), [])
        self.assertEqual(sorted(os.listdir(self.tmp)), ["c", "outside", "s"])
        from bifrost import controls
        self.assertEqual(len(controls.FLIP_FILES), 8)

    def test_a_noop_flip_and_the_dry_default_change_nothing(self):
        rc, out = run(["flip", "sweep.pause", "on", "--by", "lead", "--reason", "r"], self.tmp)
        self.assertEqual((rc, len(out)), (0, 1))
        self.assertTrue(out[0].startswith("WOULD"), out)
        self.assertEqual((self.tree(), lines(self.tmp)), ([], []))
        rc, out = run(["flip", "cut.apply", "off", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 0)
        self.assertIn("noop", out[0])
        ls = lines(self.tmp)
        self.assertEqual(len(ls), 1)
        self.assertIn("noop", ls[0]["cmd"])
        self.assertEqual(ls[0]["before"], ls[0]["after"])
        self.assertEqual(self.tree(), [os.path.join(self.tmp, "c", LOG)])


class FlipSafeSideTests(Base):
    """Ruling 07-12 09:1x: flip goes only to the safe side (stop files ON, apply/live files OFF); the live side needs the existing evidence gate."""
    LIVE_ON = ["controls.live", "cut.apply", "release-tick.apply", "queue-tick.send", "merge-failed.apply"]
    STOP = ["sweep.pause", "pickup.pause", "pickup-tick.stop"]

    def where(self, n):
        return os.path.join(self.tmp, "c" if n in ("controls.live", "sweep.pause", "pickup.pause") else "s", n)

    def test_creating_a_live_or_apply_file_is_refused_and_names_the_existing_command(self):
        for n in self.LIVE_ON:
            rc, out = run(["flip", n, "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2, n)
            self.assertTrue(out[0].startswith("NOT CHECKED") and "switch" in out[0] and "--evidence" in out[0], out)
            self.assertFalse(os.path.lexists(self.where(n)), n)
        self.assertEqual(self.tree(), [])

    def test_lifting_a_pause_or_stop_is_refused(self):
        for n in self.STOP:
            json.dump({}, open(self.where(n), "w"))
            rc, out = run(["flip", n, "off", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2, n)
            self.assertTrue(out[0].startswith("NOT CHECKED"), out)
            self.assertTrue(os.path.exists(self.where(n)), n)
        self.assertEqual(sorted(os.path.basename(x) for x in self.tree()), sorted(self.STOP))

    def test_the_safe_side_still_works(self):
        for n in self.STOP:
            rc, out = run(["flip", n, "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 0, out)
            self.assertTrue(os.path.isfile(self.where(n)))
        for n in self.LIVE_ON:
            json.dump({}, open(self.where(n), "w"))
            rc, out = run(["flip", n, "off", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 0, out)
            self.assertFalse(os.path.lexists(self.where(n)))

    def test_a_non_ascii_or_odd_by_is_refused(self):
        for by in ["\u0430lan", "al\u0430n", "a\nb", "_x", "x" * 65, "a/b", "\u200bx"]:
            rc, out = run(["flip", "sweep.pause", "on", "--by", by, "--reason", "r", "--apply"], self.tmp)
            self.assertEqual(rc, 2, repr(by))
            self.assertTrue(out[0].startswith("REFUSED"), out)
        self.assertEqual(self.tree(), [])
        rc, out = run(["flip", "sweep.pause", "on", "--by", "alan.x-1@y", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 0, out)

    def test_the_flag_is_written_tmp_then_replaced_and_a_planted_tmp_link_is_not_followed(self):
        outside = os.path.join(self.tmp, "outside")
        open(outside, "w").write("keep")
        tmp = os.path.join(self.tmp, "c", "sweep.pause.tmp.%d" % os.getpid())
        os.symlink(outside, tmp)
        rc, out = run(["flip", "sweep.pause", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertEqual(open(outside).read(), "keep")
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "c", "sweep.pause")))
        os.remove(tmp)
        calls = []
        orig = os.replace
        os.replace = lambda a, b: (calls.append((os.path.basename(a), os.path.basename(b))), orig(a, b))[1]
        try:
            rc, out = run(["flip", "sweep.pause", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        finally:
            os.replace = orig
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0].startswith("sweep.pause.tmp.") and calls[0][1] == "sweep.pause", calls)
        self.assertEqual(sorted(os.listdir(os.path.join(self.tmp, "c"))), ["controls-log.jsonl", "sweep.pause"])

    def test_a_noop_whose_log_cannot_be_written_prints_the_failure(self):
        os.makedirs(os.path.join(self.tmp, "c", LOG))
        rc, out = run(["flip", "cut.apply", "off", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertTrue(out[0].startswith("NOT CHECKED"), out)
        self.assertFalse(any(x.startswith("noop") for x in out), out)


class ArchiveTests(Base):
    def put(self, n_test, n_real):
        rows = [json.dumps(dict(ts="t", cmd="recheck", target=str(i), by="X", reason="recheck", before="b", after="PASS")) for i in range(n_test)]
        rows += [json.dumps(dict(ts=NOW, cmd="flip", target="cut.apply", by="lead", reason="r", before="off", after="on")) for _ in range(n_real)]
        open(os.path.join(self.tmp, "c", LOG), "w").write("\n".join(rows) + "\n")

    def test_the_test_lines_are_archived_by_count_and_never_lost(self):
        self.put(49, 2)
        arch = os.path.join(self.tmp, "c", "controls-log.test-archive.jsonl")
        rc, out = run(["archive-test-lines", "--by", "lead", "--reason", "r"], self.tmp)
        self.assertEqual((rc, os.path.exists(arch), len(lines(self.tmp))), (0, False, 51))
        self.assertTrue(out[0].startswith("WOULD"), out)
        rc, out = run(["archive-test-lines", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 0, out)
        a = [json.loads(x) for x in open(arch).read().splitlines()]
        self.assertEqual(len(a), 50)
        self.assertEqual(a[-1], dict(count_in=49, count_out=49))
        self.assertTrue(all(x["by"] == "X" for x in a[:-1]))
        live = lines(self.tmp)
        self.assertEqual(len([x for x in live if x["by"] == "X"]), 0)
        self.assertEqual(len(live), 3)       # 2 real lines and the one line of the archive command
        self.assertEqual(live[-1]["cmd"], "archive-test-lines")
        # a second run finds nothing to move and never overwrites the archive
        rc, out = run(["archive-test-lines", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 0)
        self.assertIn("noop", out[0])
        self.assertEqual(len(open(arch).read().splitlines()), 50)
        # a count that does not match leaves the original file whole
        self.put(49, 2)
        os.remove(arch)
        whole = open(os.path.join(self.tmp, "c", LOG)).read()
        from bifrost import controls
        rc, out = controls.archive_test_lines(os.path.join(self.tmp, "c"), "lead", "r", True, NOW, count=lambda p: 48)
        self.assertEqual(rc, 2)
        self.assertTrue(out[0].startswith("NOT CHECKED"), out)
        self.assertEqual(open(os.path.join(self.tmp, "c", LOG)).read(), whole)
        self.assertFalse(os.path.exists(arch))

    def test_switch_and_flip_share_the_log_writer(self):
        from bifrost import controls
        calls = []
        orig = controls.append_log
        controls.append_log = lambda ctl, e: (calls.append(e), orig(ctl, e))[1]
        try:
            ev = os.path.join(self.tmp, "ev")
            open(ev, "w").write("a\nb\nc\n")
            rc1, o1 = run(["switch", "controls", "live", "--by", "lead", "--reason", "r", "--apply", "--evidence", ev, "--repo", ROOT], self.tmp)
            rc2, o2 = run(["flip", "sweep.pause", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        finally:
            controls.append_log = orig
        self.assertEqual((rc1, rc2), (0, 0), (o1, o2))
        self.assertEqual(len(calls), 2)
        base = {"ts", "cmd", "target", "by", "reason", "before", "after"}
        self.assertTrue(base <= set(calls[0]) and base <= set(calls[1]))
        self.assertEqual(set(calls[1]), base)
        self.assertEqual(calls[0]["cmd"], "switch")
        self.assertEqual(calls[1]["cmd"], "flip")


class RecheckLogTests(Base):
    def test_recheck_has_its_own_log_file_not_the_real_one(self):
        from bifrost import controls, recheck
        self.assertNotEqual(recheck.LOG_FILE, controls.LOG)


class LogPathSafetyTests(Base):
    """Fix round: the log path is checked with lstat and opened without following or blocking."""
    ARGS = ["flip", "sweep.pause", "on", "--by", "lead", "--reason", "r", "--apply"]

    def test_a_symlink_log_path_is_refused_and_nothing_is_written_through_it(self):
        target = os.path.join(self.tmp, "elsewhere.jsonl")
        open(target, "w").write("keep\n")
        os.symlink(target, os.path.join(self.tmp, "c", LOG))
        rc, out = run(self.ARGS, self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertTrue(out[0].startswith("NOT CHECKED"), out)
        self.assertEqual(open(target).read(), "keep\n")
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "c", "sweep.pause")))

    def test_a_dangling_symlink_log_path_is_refused_and_not_created(self):
        target = os.path.join(self.tmp, "nowhere.jsonl")
        os.symlink(target, os.path.join(self.tmp, "c", LOG))
        rc, out = run(self.ARGS, self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(target))
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "c", "sweep.pause")))

    def test_a_fifo_log_path_does_not_hang(self):
        import subprocess
        os.mkfifo(os.path.join(self.tmp, "c", LOG))
        code = ("import sys; sys.path[:0] = [%r, %r]; import controls; out = []; "
                "rc = controls.main(%r, clock=lambda: 1, out=out.append, env={}); print(rc, out[0][:11])"
                % (os.path.join(ROOT, "tools"), os.path.join(ROOT, "engine"),
                   self.ARGS + ["--controls", os.path.join(self.tmp, "c"), "--state-dir", os.path.join(self.tmp, "s")]))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "2 NOT CHECKED", r)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "c", "sweep.pause")))

    def test_a_folder_at_the_log_path_is_refused(self):
        os.mkdir(os.path.join(self.tmp, "c", LOG))
        rc, out = run(self.ARGS, self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertTrue(out[0].startswith("NOT CHECKED"), out)

    def test_a_regular_log_still_gets_its_line(self):
        rc, out = run(self.ARGS, self.tmp)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(lines(self.tmp)), 1)


class PickupStopResumeTests(Base):
    """Fix round (PM ruling 12:16): pickup-tick.stop is lifted with 'controls resume', like the two pauses."""
    STOP = os.path.join("s", "pickup-tick.stop")

    def test_resume_lifts_pickup_tick_stop(self):
        run(["flip", "pickup-tick.stop", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        f = os.path.join(self.tmp, self.STOP)
        self.assertTrue(os.path.isfile(f))
        rc, out = run(["resume", "pickup-tick.stop", "--by", "lead", "--reason", "go", "--apply"], self.tmp)
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.lexists(f))
        self.assertEqual([e["cmd"] for e in lines(self.tmp)], ["flip", "resume"])
        self.assertEqual(lines(self.tmp)[1]["target"], "pickup-tick.stop")

    def test_resume_dry_changes_nothing(self):
        run(["flip", "pickup-tick.stop", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        rc, out = run(["resume", "pickup-tick.stop", "--by", "lead", "--reason", "go"], self.tmp)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out[0].startswith("WOULD"), out)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, self.STOP)))

    def test_flip_off_is_refused_and_the_message_names_resume(self):
        run(["flip", "pickup-tick.stop", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        rc, out = run(["flip", "pickup-tick.stop", "off", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
        self.assertEqual(rc, 2, out)
        self.assertIn("controls resume pickup-tick.stop", out[0])
        self.assertNotIn("no controls command", out[0])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, self.STOP)))

    def test_resume_without_the_state_dir_is_refused(self):
        rc, out = run(["resume", "pickup-tick.stop", "--by", "lead", "--reason", "go", "--apply", "--controls", os.path.join(self.tmp, "c")], self.tmp, extra=False)
        self.assertEqual(rc, 2, out)
        self.assertIn("--state-dir", out[0])

    def test_the_two_pauses_still_resume(self):
        for n in ("sweep", "pickup"):
            run(["flip", n + ".pause", "on", "--by", "lead", "--reason", "r", "--apply"], self.tmp)
            rc, out = run(["resume", n, "--by", "lead", "--reason", "go", "--apply"], self.tmp)
            self.assertEqual(rc, 0, out)
            self.assertFalse(os.path.lexists(os.path.join(self.tmp, "c", n + ".pause")))


if __name__ == "__main__":
    unittest.main()
