"""Cut live gate: ONE clean dry slot is enough (Alan 05-12 ~11:15, re-confirmed 06-12 11:4x). The cut gate has its own constant live_gate.CUT_NEED = 1;
live_gate.NEED = 3 stays for release_exec (tools/release_exec.py) and every other user. The newest record must still be clean and fresh; NO GREEN COMMIT is still not clean."""
import datetime
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import test_g11_cut_live_gate as t  # noqa: E402
import test_g11_cut_run as base  # noqa: E402
from bifrost import live_gate  # noqa: E402

REFUSED = "NOT CHECKED: cut live refused, %d of 1 clean dry run kept"
OLD, MID, NEW = t.SLOTS


class OneSlot(t.Base):
    def test_the_constants(self):
        self.assertEqual(live_gate.CUT_NEED, 1)
        self.assertEqual(live_gate.NEED, 3)                                      # release_exec keeps its three

    def test_one_clean_record_allows_the_live_cut(self):
        self.touch("cut.apply")
        self.put(NEW, t.rec(NEW))
        code, run, _ = self.go()
        self.assertEqual(code, 0)
        self.assertEqual(run.calls[0][1:], [t.cut_run.DAILY_CUT, "--state", self.state, "--apply", "--min", "1"])
        self.assertTrue(os.path.isfile(os.path.join(self.state, "cut.json")))

    def test_no_record_refuses(self):
        self.touch("cut.apply")
        code, run, alerts = self.go()
        self.assertEqual((code, self.lines, run.calls, alerts), (2, [REFUSED % 0], [], []))
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))

    def test_newest_not_clean_refuses_even_if_older_ones_are_clean(self):
        self.touch("cut.apply")
        self.put(OLD, t.rec(OLD))
        self.put(MID, t.rec(MID))
        self.put(NEW, t.rec(NEW, clean=False))
        code, run, _ = self.go()
        self.assertEqual((code, self.lines, run.calls), (2, [REFUSED % 0], []))

    def test_no_green_commit_is_not_clean(self):
        self.touch("cut.apply")
        self.put(NEW, t.rec(NEW, state="not_checked", clean=False))
        self.assertFalse(live_gate.is_clean(0, "cut", "no", ("NO GREEN COMMIT",)))
        code, run, _ = self.go()
        self.assertEqual((code, run.calls), (2, []))

    def test_a_stale_newest_record_refuses(self):
        self.touch("cut.apply")
        self.put(NEW, t.rec(NEW))
        late = base.NOW + datetime.timedelta(hours=72)                           # NEW slot 2026-12-01-12 is then 84 h old
        code, run, _ = self.go(now=late)
        self.assertEqual((code, self.lines, run.calls), (2, [REFUSED % 0], []))

    def test_count_clean_with_need_one_looks_only_at_the_newest(self):
        self.seed()
        self.assertEqual(live_gate.count_clean(self.dry, t.NOW_S, need=live_gate.CUT_NEED), 1)
        self.assertEqual(live_gate.count_clean(self.dry, t.NOW_S), 3)            # the default is unchanged
        self.put(NEW, t.rec(NEW, clean=False))
        self.assertEqual(live_gate.count_clean(self.dry, t.NOW_S, need=1), 0)
        self.assertEqual(live_gate.count_clean(self.dry, t.NOW_S), 0)


if __name__ == "__main__":
    unittest.main()
