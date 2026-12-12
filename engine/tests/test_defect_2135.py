"""Row 2135: the sweep reads the cut (--cut, --repo on the cron line); not_left_out_of_a_cut gives pass or fail for a Merged row.
Fake KV, fake git and temp files only. Helpers are the ones of test_g11_v1_n2c_sweep_readers."""
import unittest

import test_g11_v1_n2c_sweep_readers as n2c
import sweep_tick

EV = {t: [{"event": "MERGED", "ts": n2c.NOW - n2c.H, "entered": n2c.NOW - n2c.H, "written": n2c.NOW - n2c.H}] for t in ("2116", "2117")}


class Defect2135(n2c.Base):
    def cron(self, *extra):
        out = []
        sweep_tick.main(["--print-cron", "--state-dir", "/s", "--checkout", "/c", *extra], out=out.append)
        return out[1]

    def read(self, git_code, *args):
        p = self.cut_file(n2c.GOOD_CUT)
        self.go({"2116": n2c.merged(), "2117": n2c.merged()}, *(args or ("--cut", p, "--repo", self.sd)), events=EV, git=n2c.FakeGit(git_code))

    def test_cron_line_has_cut_and_repo(self):
        line = self.cron("--cut", "/s/cut.json", "--repo", "/r")
        self.assertIn("--events /s/sweep-events.json --cut /s/cut.json --repo /r >> ", line)
        self.assertNotIn("--cut", self.cron())

    def test_a_row_in_the_cut_passes(self):
        # the sha is not in the cut tag (git exit 1): the row waits for the next cut, pass
        self.read(1)
        self.assertIn("sweep 2116 stage 5 hour 1 rung cut pass", self.lines)

    def test_a_row_left_out_fails(self):
        # the sha is in the cut tag and the row is still Merged (git exit 0): left out, fail
        self.read(0)
        self.assertIn("sweep 2116 stage 5 hour 1 rung cut fail", self.lines)

    def test_no_green_commit_is_the_reported_reason(self):
        # no green commit means no cut file: nothing is passed, the row is NOT CHECKED and the reason is printed
        self.read(1, "--repo", self.sd)
        self.assertIn("NOT CHECKED: ticket 2116: gather cut was not read: the cut has no tag", self.lines)
        self.assertFalse([l for l in self.lines if "rung cut pass" in l])
        self.assertFalse([l for l in self.lines if "rung cut fail" in l])

    def test_2116_and_2117_are_read(self):
        self.read(1)
        for t in ("2116", "2117"):
            self.assertIn("sweep %s stage 5 hour 1 rung cut pass" % t, self.lines)
            self.assertNotIn("NOT CHECKED: ticket %s: gather cut was not read" % t, self.lines)
        self.assertIn("shadow=True", self.lines[-1])


if __name__ == "__main__":
    unittest.main()
