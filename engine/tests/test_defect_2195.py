"""Row 2195: the cut runner, the by-eye line, the build-stop tick (Hawkeye's hostile read of the cut_run / byeye / build_progress files; the real cut, the real Node ledger, KV, Dum-E and gh are NOT run).
AP1 cut_run: a dry run passes --no-send and --state, cut.apply must be a non-empty regular file, an unreadable or non-X.Y.Z cut.version is NOT CHECKED rc 2, a skip never overwrites an unpublished real cut;
AP2 byeye: NO allow-list; a bot (the - _ and case strip), the PR author, the row owner or a bad shape is refused, one other valid login counts (LIMIT: any other valid login counts);
AP3 build_progress_tick: one BUILD_STOPPED per stop, a wrong-type result entry is NOT CHECKED for that ticket only, stale results / future since / an hour beyond the elapsed time are NOT CHECKED;
AP4 the small items; AP5 a dry run still prints its DAILY CUT line and writes its own cut-dry file, and sends nothing.
Fakes only: temp state folders, a recording run(), a stub daily_cut script; no cut, no message, no clock, no network.
LIMIT: the live crontab, the live daily_cut and the real ledger are NOT CHECKED."""
import datetime
import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "engine", "tower"))
import build_progress_tick as bpt  # noqa: E402
import cut_run  # noqa: E402
import daily_cut  # noqa: E402
from bifrost import byeye, db, ledger, red_marker  # noqa: E402
import test_g11_cut_run as base  # noqa: E402
import test_g11_v1_n3b_build_stop as n3b  # noqa: E402

CUT_TXT, SKIP_TXT, NOW = base.CUT_TXT, base.SKIP_TXT, base.NOW
H8 = "a" * 8


class Cut(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.state = self.d.name
        self.addCleanup(self.d.cleanup)
        self.lines = []
        self.clock = base.Clock()

    def go(self, text=CUT_TXT, rc=0, extra=(), reader=None):
        run = base.run_of(rc, text)
        alerts = []
        code = cut_run.main(["--state", self.state, "--macos-workflow", "macOS smoke", *extra], run=run, reader=reader or base.Reader([base.wf("Tests"), base.wf("macOS smoke")]),
                            alert=lambda why: alerts.append(why) or {"status": "sent"}, now=NOW, out=self.lines.append, sleep=self.clock.sleep, clock=self.clock.now,
                            slot_alert=lambda why, slot, kind: {"status": "sent"})
        return code, run, alerts

    def apply_file(self, content="x"):
        with open(os.path.join(self.state, "cut.apply"), "w") as f:
            f.write(content)
        os.makedirs(os.path.join(self.state, "cut-dry"), exist_ok=True)
        for slot in ("2026-11-30-12", "2026-12-01-00", "2026-12-01-12"):
            with open(os.path.join(self.state, "cut-dry", slot + ".json"), "w") as f:
                json.dump({"slot": slot, "when": slot + ":00", "exit": 0, "state": "cut", "alert": "no", "clean": True}, f)

    def test_cut_run_dry_is_dry_and_apply_and_version_are_strict(self):      # AP1
        code, run, _ = self.go()
        argv = run.calls[0]
        self.assertIn("--no-send", argv)      # (1) a dry run sends nothing and writes no daily_cut.log
        self.assertEqual(argv[argv.index("--state") + 1], self.state)      # (2) --state is forwarded
        self.assertNotIn("--apply", argv)
        for kind in ("dir", "symlink", "empty"):      # (3) cut.apply must be a non-empty regular file: no cut is made
            for n in os.listdir(self.state):
                p = os.path.join(self.state, n)
                if os.path.islink(p) or os.path.isfile(p):
                    os.remove(p)
            ap = os.path.join(self.state, "cut.apply")
            if os.path.isdir(ap):
                os.rmdir(ap)
            if kind == "dir":
                os.mkdir(ap)
            elif kind == "symlink":
                with open(os.path.join(self.state, "target"), "w") as f:
                    f.write("x")
                os.symlink(os.path.join(self.state, "target"), ap)
            else:
                open(ap, "w").close()
            self.lines.clear()
            code, run, _ = self.go()
            self.assertEqual((code, run.calls), (2, []), kind)
            self.assertTrue(any("NOT CHECKED" in x and "cut.apply" in x for x in self.lines), (kind, self.lines))
        os.rmdir(os.path.join(self.state, "cut.apply")) if os.path.isdir(os.path.join(self.state, "cut.apply")) else os.remove(os.path.join(self.state, "cut.apply"))
        for bad in ("9.9", "abc", "1.3.5-rc1", "1.3.5\n1.3.6", "v1.3.5"):      # (4) a cut.version that is not X.Y.Z, or cannot be read, is NOT CHECKED rc 2, never the default version
            with open(os.path.join(self.state, "cut.version"), "w") as f:
                f.write(bad + "\n")
            self.lines.clear()
            code, run, _ = self.go()
            self.assertEqual((code, run.calls), (2, []), bad)
            self.assertTrue(any("NOT CHECKED" in x and "cut.version" in x for x in self.lines), (bad, self.lines))
        os.remove(os.path.join(self.state, "cut.version"))
        os.mkdir(os.path.join(self.state, "cut.version"))
        code, run, _ = self.go()
        self.assertEqual((code, run.calls), (2, []))
        os.rmdir(os.path.join(self.state, "cut.version"))
        with open(os.path.join(self.state, "cut.version"), "w") as f:
            f.write("1.5.0\n")
        code, run, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(run.calls[0][run.calls[0].index("--version") + 1], "1.5.0")      # a good X.Y.Z still passes
        os.remove(os.path.join(self.state, "cut.version"))
        self.apply_file()      # (5) a skip never overwrites an unpublished real cut
        real = {"tag": "v1.3.5", "ubuntu": "pass", "macos": "not run", "published": False, "actor": "cut-run", "when": "2026-12-01T12:00:07+04:00"}
        with open(os.path.join(self.state, "cut.json"), "w") as f:
            json.dump(real, f)
        self.lines.clear()
        code, run, _ = self.go(text=SKIP_TXT)
        self.assertEqual(code, 0)
        with open(os.path.join(self.state, "cut.json")) as f:
            self.assertEqual(json.load(f), real)
        self.assertTrue(any("unpublished" in x for x in self.lines), self.lines)      # kept, and said so
        keep = os.path.join(self.state, "other.json")      # a skip over a published cut, or over none, still writes the skip
        code, run, _ = self.go(text=SKIP_TXT, extra=("--out", keep))
        with open(keep) as f:
            self.assertTrue(json.load(f)["skipped"])
        save = daily_cut.STATE      # (6) daily_cut takes --state
        try:
            with self.assertRaises(Exception):
                daily_cut.main(["--state", self.state, "--no-send"], reader=base.Reader(fail=True))
            self.assertEqual(daily_cut.STATE, self.state)
        finally:
            daily_cut.STATE = save

    def test_a_dry_run_still_prints_and_writes_its_own_file(self):      # AP5
        sends = os.path.join(self.state, "sends")
        stub = os.path.join(self.state, "stub_cut.py")
        with open(stub, "w") as f:
            f.write("import sys\nif '--no-send' not in sys.argv:\n    open(%r, 'a').write('sent\\n')\nprint(%r)\n" % (sends, CUT_TXT))
        old = cut_run.DAILY_CUT
        self.lines.clear()
        cut_run.DAILY_CUT = stub
        try:
            code = cut_run.main(["--state", self.state, "--macos-workflow", "macOS smoke"], reader=base.Reader([base.wf("Tests"), base.wf("macOS smoke")]), now=NOW, out=self.lines.append,
                                sleep=self.clock.sleep, clock=self.clock.now, slot_alert=lambda why, slot, kind: {"status": "sent"})
        finally:
            cut_run.DAILY_CUT = old
        self.assertEqual(code, 0, self.lines)
        self.assertEqual(sum(1 for x in self.lines if x.startswith("DAILY CUT")), 1, self.lines)      # 1 screen line
        self.assertTrue(os.path.isfile(os.path.join(self.state, "cut-dry", "2026-12-02-00.json")))      # 1 cut-dry file
        self.assertFalse(os.path.exists(sends))      # 0 sends

    def test_byeye_refuses_bots_author_owner_and_bad_shapes(self):      # AP2
        def looker(name, author="Builder", owner="Owner"):
            line = "BYEYE 12 %s OK (%s, widths 1400 900)" % (H8, name)
            f = {"ticket": "7", "pr": 12, "head8": H8, "pr_author": author, "not_checked": [], "byeyes": [{"id": 1, "user": {"login": "shared"}, "body": line, "created_at": "2020-01-01T00:00:00Z"}]}
            return byeye.oks_of("7", f, owner)[0]
        refused = ["Dum-E", "dum-e", "dume-", "d-u-m-e", "dume_", "insyncalan", "Builder", "Owner", "", "has space", "a/b", "x" * 40]
        for name in refused:
            self.assertEqual(looker(name), [], name)
        self.assertEqual([o["reader"] for o in looker("someone-else")], ["someone-else"])      # one other valid login counts: there is no allow-list
        self.assertEqual([o["reader"] for o in looker("ok")], ["ok"])      # LIMIT: any other valid login counts

    def test_build_stopped_fires_once_and_stale_results_are_not_checked(self):      # AP3
        class B(n3b.Base):
            def runTest(self):
                pass
        b = B()
        b.setUp()
        try:
            b.seed("10")
            bundles = os.path.join(b.dir, "bundles")
            res = b.results({"10": n3b.entry(hour=5)})
            lines = []
            rc = bpt.main(["--results", res, "--apply", "--db", b.dbpath, "--switch", b.switch, "--bundle-dir", bundles], reader=lambda: ({"10": n3b.ROWS["10"]}, []), out=lines.append,
                          clock=lambda: n3b.NOW, runner=lambda argv: 0, kv_open=lambda: n3b.FakeKV())
            self.assertEqual(rc, 0, lines)
            for f in os.listdir(bundles):      # the once-file is lost: the next run (another hour, the same window) must not write a second event
                if f.endswith(".done"):
                    os.remove(os.path.join(bundles, f))
            res = b.results({"10": n3b.entry(hour=6)}, "r2.json")
            lines = []
            bpt.main(["--results", res, "--apply", "--db", b.dbpath, "--switch", b.switch, "--bundle-dir", bundles], reader=lambda: ({"10": n3b.ROWS["10"]}, []), out=lines.append,
                     clock=lambda: n3b.NOW + 3600, runner=lambda argv: 0, kv_open=lambda: n3b.FakeKV())
            con = db.connect(b.dbpath)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE ticket = '10' AND kind = 'BUILD_STOPPED'").fetchone()[0], 1, lines)      # (1) one BUILD_STOPPED per stop
            con.close()
            rows = {"10": n3b.ROWS["10"], "20": n3b.ROWS["20"]}      # (2) an entry of the wrong type is NOT CHECKED for that ticket only
            res = b.results({"10": n3b.entry(hour=2, history=(1,)), "20": [1, 2]}, "r3.json")
            lines = []
            rc = bpt.main(["--results", res], reader=lambda: (rows, []), out=lines.append, clock=lambda: n3b.NOW)
            self.assertEqual(rc, 2)
            self.assertTrue(any(x.startswith("ticket 10 ") and "NOT CHECKED" not in x for x in lines), lines)
            self.assertTrue(any(x.startswith("ticket 20 NOT CHECKED") for x in lines), lines)
            def written(w):
                return b.results({"10": n3b.entry(hour=5), "written_at": w}, "w%s.json" % abs(hash(repr(w))))
            old = n3b.NOW - 7 * 86400
            for w in (old, n3b.NOW + 100, True, 0, -5, "x", 1.5, None):      # (3) a timestamp INSIDE the file that is old, future or unreadable is NOT CHECKED
                lines = []
                path = written(w)
                rc = bpt.main(["--results", path], reader=lambda: ({"10": n3b.ROWS["10"]}, []), out=lines.append, clock=lambda: n3b.NOW)
                self.assertEqual(rc, 2, (w, lines))
                self.assertTrue(any(x.startswith("ticket 10 NOT CHECKED") and "written_at" in x for x in lines), (w, lines))
            nots = b.results({"10": n3b.entry(hour=5)}, "none.json")      # no timestamp inside: the file time is never used, however old the file is
            os.utime(nots, (n3b.NOW - 7 * 86400, n3b.NOW - 7 * 86400))
            lines = []
            bpt.main(["--results", nots], reader=lambda: ({"10": n3b.ROWS["10"]}, []), out=lines.append, clock=lambda: n3b.NOW)
            self.assertFalse(any("written_at" in x or "stale" in x for x in lines), lines)
            ok = written(n3b.NOW - 3600)
            lines = []
            bpt.main(["--results", ok], reader=lambda: ({"10": n3b.ROWS["10"]}, []), out=lines.append, clock=lambda: n3b.NOW)
            self.assertFalse(any("written_at" in x for x in lines), lines)
        finally:
            b.doCleanups()

    def test_cut_run_small_items(self):      # AP4
        # (1) a BAD word on ANY line of the daily_cut output is no cut, not only on the DAILY CUT line
        bad_word = cut_run.BAD[0]
        code, run, alerts = self.go(text="NOTE: " + bad_word + "\n" + CUT_TXT)
        self.assertEqual(code, 1, self.lines)
        # (2) newest() by parsed time (+02:00 against Z), and a created_at that is not text never raises
        runs = [{"name": "Tests", "created_at": "2026-12-02T10:30:00+02:00", "id": 1}, {"name": "Tests", "created_at": "2026-12-02T09:00:00Z", "id": 2}]
        self.assertEqual(cut_run.newest(runs, "Tests")["id"], 2)      # 09:00Z is later than 08:30Z
        odd = runs + [{"name": "Tests", "created_at": 5, "id": 3}, {"name": "Tests", "created_at": {"x": 1}, "id": 4}]
        self.assertEqual(cut_run.newest(odd, "Tests")["id"], 2)
        self.assertIn(cut_run.gate_of(odd, "Tests", None), ("pass", "fail", cut_run.PENDING))      # no TypeError
        # (3) a stage 2 row under a key that is not a plain number is NOT CHECKED, never skipped without a word
        nc = []
        got = bpt.stage_2({"10": {"stage": 2, "stage_numbering": 2}, "1x": {"stage": 2, "stage_numbering": 2}, "٣": {"stage": 2, "stage_numbering": 2}}, nc)
        self.assertEqual(got, ["10"])
        self.assertEqual(len(nc), 2, nc)
        self.assertTrue(all("NOT CHECKED" in x for x in nc), nc)
        # (4) --check-slot of a slot that never started is rc 2
        out = []
        with tempfile.TemporaryDirectory() as fresh:
            rc = cut_run.check_slot(fresh, NOW, lambda why, slot, kind: {"status": "sent"}, out.append)
        self.assertEqual(rc, 2, out)


if __name__ == "__main__":
    unittest.main()
