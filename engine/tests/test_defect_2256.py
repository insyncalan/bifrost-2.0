"""Row 2256 (follow-up of row 2185): (1) release_tick_run refuses a cut FILE whose time is in the future by more than the skew limit (SKEW_S = 300 s, the one constant the read-time check already uses; the builder keeps 300); (2) box_state keeps the OLD file, rc 2, NOT CHECKED, when EVERY box is STALE.
STALE (read from tools/box_state.py read_state): a box with NO up sample, or whose single up sample is older than FRESH_S (45 s) or ahead of now by more than SKEW_S. DOWN: a FRESH up sample whose value is not 1 (up 0, the scrape failed): a true state, still written. Two up series for one box is a conflict, not STALE (never guessed: written as up false with its reason, as before).
Fake KV, fake Prometheus and a fake runner only: no network."""
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "tools"))
import release_tick_run as rtr  # noqa: E402
from test_defect_2185 import APPLIED, GOOD_CUT, NOW as CUT_NOW, Fake, Runner  # noqa: E402
import test_g11_box_state as tb  # noqa: E402


class FutureCutFile(Runner):
    def at(self, offset_s, apply=True, cut=GOOD_CUT):
        """Run the tick with the cut file's time = the tick's now + offset_s seconds."""
        path = os.path.join(self.sd, "cut.json")
        with open(path, "w") as f:
            json.dump(cut, f)
        t = CUT_NOW.timestamp() + offset_s
        os.utime(path, (t, t))
        flag = os.path.join(self.sd, "release-tick.apply")
        if apply:
            open(flag, "w").close()
        fake = Fake((0, APPLIED))
        self.lines.clear()
        rc = rtr.main(["--state-dir", self.sd, "--repo-dir", "/x/co"], run=fake, now=CUT_NOW, out=self.lines.append)
        return rc, fake

    def test_a_cut_file_in_the_future_is_not_checked(self):
        rc, fake = self.at(116 * 86400)
        self.assertEqual((rc, fake.calls), (2, []))
        why = [x for x in self.lines if x.startswith("NOT CHECKED") or "not run" in x]
        self.assertEqual(len(why), 1, self.lines)
        self.assertIn("in the future", why[0])
        self.assertIn("limit is %d s" % rtr.SKEW_S, why[0])
        self.assertIn("%d s" % (116 * 86400), why[0])
        rc, fake = self.at(301)
        self.assertEqual((rc, fake.calls), (2, []))

    def test_skew_inside_the_limit_and_the_old_age_rule_are_unchanged(self):
        for off in (5, 300, 0, -3600):
            rc, fake = self.at(off)
            self.assertEqual((rc, len(fake.calls)), (0, 1), off)
        rc, fake = self.at(-49 * 3600)
        self.assertEqual((rc, fake.calls), (2, []))
        self.assertTrue(any("49 h old" in x or "h old" in x for x in self.lines), self.lines)

    def test_an_unreadable_cut_time_is_not_checked_without_a_crash(self):
        cut = os.path.join(self.sd, "cut.json")
        open(os.path.join(self.sd, "release-tick.apply"), "w").close()
        outcomes = []
        for kind in ("dir", "dangling", "outside"):
            if os.path.lexists(cut):
                os.remove(cut) if not os.path.isdir(cut) else os.rmdir(cut)
            if kind == "dir":
                os.mkdir(cut)
            elif kind == "dangling":
                os.symlink(os.path.join(self.sd, "nowhere.json"), cut)
            else:
                other = os.path.join(self._t.name + "-outside.json")
                Path(other).write_text(json.dumps(GOOD_CUT))
                self.addCleanup(os.remove, other)
                os.symlink(other, cut)
            fake, lines = Fake((0, APPLIED)), []
            rc = rtr.main(["--state-dir", self.sd, "--repo-dir", "/x/co"], run=fake, now=CUT_NOW, out=lines.append)
            outcomes.append((kind, rc, fake.calls))
            self.assertTrue(any("NOT CHECKED" in x or "not run" in x for x in lines), (kind, lines))
        self.assertEqual([(k, rc, c) for k, rc, c in outcomes], [("dir", 2, []), ("dangling", 2, []), ("outside", 2, [])])


class AllStale(tb.Base):
    def old_file(self):
        self.run_tool(self.prom(), "--write")
        return Path(self.state).read_text()

    def test_all_stale_boxes_keep_the_old_file_all_down_writes(self):
        before = self.old_file()
        stale = [tb.sample("tower", 1, ts=tb.NOW - 46), tb.sample("creaite-stark", 1, ts=tb.NOW - 400)]
        code = self.run_tool(self.prom(tb.fixture(up=stale)), "--write")
        self.assertEqual(code, 2, self.out)
        self.assertEqual(Path(self.state).read_text(), before)
        self.assertEqual(self.files(), ["box-state.json"])
        self.assertEqual(sorted(x.split(":")[1].strip() for x in self.out if x.startswith("NOT CHECKED: box ")), ["box creaite-stark", "box tower"], self.out)      # one line per box, as for Prometheus down (row 2185)
        self.assertIn("all STALE", " ".join(self.out))
        down = [tb.sample("tower", 0), tb.sample("creaite-stark", 0)]
        code = self.run_tool(self.prom(tb.fixture(up=down)), "--write")
        self.assertEqual(code, 0, self.out)
        boxes = self.loaded()["boxes"]
        self.assertEqual([boxes[b]["up"]["value"] for b in tb.BOXES], [False, False])
        self.assertNotEqual(Path(self.state).read_text(), before)

    def test_no_sample_for_any_box_in_a_populated_answer_is_all_stale(self):
        before = self.old_file()
        code = self.run_tool(self.prom(tb.fixture(up=[tb.sample("someone-else", 1)])), "--write")
        self.assertEqual((code, Path(self.state).read_text()), (2, before))

    def test_mixed_boxes_and_the_old_refusals_are_unchanged(self):
        self.old_file()
        mixed = [tb.sample("tower", 1), tb.sample("creaite-stark", 1, ts=tb.NOW - 400)]
        code = self.run_tool(self.prom(tb.fixture(up=mixed)), "--write")
        self.assertEqual(code, 0, self.out)
        self.assertEqual([self.loaded()["boxes"][b]["up"]["value"] for b in tb.BOXES], [True, False])
        before = Path(self.state).read_text()
        code = self.run_tool(self.prom(tb.fixture(up=[])), "--write")      # no up sample at all (row 2185)
        self.assertEqual((code, Path(self.state).read_text()), (2, before))
        down_one = [tb.sample("tower", 0), tb.sample("creaite-stark", 1, ts=tb.NOW - 400)]
        code = self.run_tool(self.prom(tb.fixture(up=down_one)), "--write")      # one Down, one STALE: written (a fresh up 0 is a true state)
        self.assertEqual(code, 0, self.out)

    def test_a_failed_write_still_leaves_the_old_file(self):
        before = self.old_file()
        os.chmod(os.path.dirname(self.state), 0o500)
        self.addCleanup(os.chmod, os.path.dirname(self.state), 0o700)
        code = self.run_tool(self.prom(), "--write")
        if os.geteuid() != 0:
            self.assertNotEqual(code, 0)
        self.assertEqual(Path(self.state).read_text(), before)


if __name__ == "__main__":
    unittest.main()
