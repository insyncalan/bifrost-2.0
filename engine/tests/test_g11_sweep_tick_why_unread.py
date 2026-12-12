"""Row 2326: sweep_tick prints WHY an input was not read, one reason per NOT CHECKED line. Nothing is made to pass: a not-read input stays NOT CHECKED (pinned in test_g11_sweep_tick.py).
Fake KV, fake git and temp files only."""
import unittest

from test_g11_v1_n2c_sweep_readers import Base, FakeGit, GOOD_CUT, NOW, SHA, H, row, merged, sweep_readers, sweep_tick

OK = lambda *a: {"released": ["1"]}      # a tag check that would say "in the cut"


class WhyUnread(Base):
    def cut_why(self, cut, r):
        w = []
        self.assertIsNone(sweep_readers.cut_data(cut, "1", r, "/r", OK, why=w))
        self.assertEqual(len(w), 1, w)
        return w[0]

    def test_each_cut_not_read_case_prints_its_own_reason(self):
        got = {
            "entered after the cut": self.cut_why(GOOD_CUT, merged(entered=100)),
            "no merge_sha": self.cut_why(GOOD_CUT, merged(sha=None)),
            "no readable when": self.cut_why({k: v for k, v in GOOD_CUT.items() if k != "when"}, merged()),
            "not stage 5": self.cut_why(GOOD_CUT, row(4, gh_state={"merge_sha": SHA})),
        }
        self.assertEqual(got, {"entered after the cut": "the row entered after the cut was made", "no merge_sha": "no merge_sha",
                               "no readable when": "the cut has no readable when", "not stage 5": "the row is not at stage 5"})
        self.assertEqual(len(set(got.values())), 4)

    def test_not_checked_line_carries_the_reason(self):
        p = self.cut_file(GOOD_CUT)
        ev = {"1": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        self.go({"1": merged(sha=None)}, "--cut", p, "--repo", self.sd, events=ev, git=FakeGit(0))
        self.assertIn("NOT CHECKED: ticket 1: gather cut was not read: no merge_sha", self.lines)
        self.assertFalse([x for x in self.lines if "rung cut pass" in x or "rung cut fail" in x])

    def test_intake_no_verdict_names_the_unchecked_flag(self):
        self.go({"1": row(0, entered=NOW)})
        mine = [x for x in self.lines if x.startswith("NOT CHECKED: ticket 1: no verdict for intake_clean")]
        self.assertEqual(len(mine), 1, self.lines)
        self.assertRegex(mine[0], r"intake_clean: .*\(a\)\(b\)|intake_clean: .*\(b\)", mine[0])
        self.assertNotIn("reason not known", mine[0])
        self.assertEqual(sweep_tick.intake_check.unclean_why(None), "the intake data was not read")

    def test_unknown_reason_is_said_not_hidden(self):
        self.lines.clear()
        from test_g11_v1_n2c_sweep_readers import Stub
        kv = Stub({"1": merged()})
        sweep_tick.main(["--state-dir", self.sd], opener=lambda by: kv, out=self.lines.append, now=NOW, env={}, gather=lambda n, t: None,
                        events={"1": [{"event": "MERGED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]})
        self.assertIn("NOT CHECKED: ticket 1: gather cut was not read: reason not known", self.lines)


if __name__ == "__main__":
    unittest.main()
