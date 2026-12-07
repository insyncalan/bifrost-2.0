"""Row 2132 (AP4, AP5): tools/pickup_tick_run.py after three_clean was removed.
AP4: an engine fault (not one row) refuses the tick: exit 2, a NOT CHECKED line, no count of moves, no second call, no builder order.
AP5: a dry tick lists the rows that would move and the rows skipped, each with its reason, and exits 0 when no engine fault occurred.
Nothing real is started: the subprocess call and the clock are handed in."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pickup_tick_run as base   # noqa: E402  (the shared Fake, Base and RUN_RE of row 1925)

FAULTS = (
    ("a raised error", RuntimeError("engine down")),
    ("exit 2 with the engine's own line", (2, "NOT CHECKED: the KV is not reachable")),
    ("an exit code outside 0 to 2", (7, base.DOC)),
    ("no output", (0, "")),
)


class EngineFault(base.Base):
    def test_an_engine_fault_still_refuses_the_tick(self):
        for mode_args, mode in (((), "dry"), (("--apply",), "apply")):
            for label, answer in FAULTS:
                self.lines.clear()
                self.seed()
                n_before = len(self.log())
                rc, fake = self.run_tool(base.Fake(answer), argv=mode_args)
                what = "%s %s" % (mode, label)
                self.assertEqual(rc, 2, what)
                self.assertEqual(len(fake.calls), 1, what)      # one call, no retry, no second try
                self.assertTrue(any(x.startswith("NOT CHECKED") for x in self.lines), (what, self.lines))
                self.assertRegex(self.lines[-1], base.RUN_RE % ("live" if mode == "apply" else "dry", "-", "-", "-", 2), what)      # 0 moves counted
                last = self.log()[-1]
                self.assertEqual((last["mode"], last["rc"], last["clean"], last["picked"]), (mode, 2, False, "-"), what)
                self.assertFalse(any(x.startswith(("SENT", "WOULD SEND")) for x in self.lines), what)      # no builder order for a refused tick
                self.assertEqual(len(self.log()), n_before + 1, what)

    def test_an_engine_fault_after_rows_were_read_moves_nothing_and_is_not_clean(self):
        text = "NOT CHECKED: pickup_path exit 2, KV write failed\n" + base.DOC
        rc, fake = self.run_tool(base.Fake((2, text)), argv=["--apply"])
        self.assertEqual((rc, len(fake.calls)), (2, 1))
        self.assertFalse(any(x.startswith("SENT") for x in self.lines), self.lines)
        self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (2, False))


class DryTick(base.Base):
    ROWS = [{"ticket": "1", "action": "pick"}, {"ticket": "2", "action": "pick"}, {"ticket": "3", "action": "pick"},
            {"ticket": "4", "action": "skip", "skipped": "held: lead wanda"}]

    def test_a_dry_tick_lists_moved_and_skipped_with_reasons(self):
        doc = json.dumps({"head": "b" * 40, "applied": False, "rows": self.ROWS}, indent=1)
        rc, fake = self.run_tool(base.Fake((0, doc)))
        self.assertEqual(rc, 0)
        self.assertNotIn("--apply", fake.calls[0][0])
        text = "\n".join(self.lines)
        for r in self.ROWS:      # every row is listed with its action, the skipped one with its reason
            self.assertIn('"ticket": "%s"' % r["ticket"], text)
        self.assertIn('"skipped": "held: lead wanda"', text)
        self.assertFalse(any(x.startswith("NOT CHECKED") for x in self.lines), self.lines)
        self.assertRegex(self.lines[-1], base.RUN_RE % ("dry", 4, 3, 1, 0))      # N=3 would move, 1 skipped, rc 0
        last = self.log()[-1]
        self.assertEqual((last["mode"], last["rc"], last["clean"], last["picked"], last["skipped"]), ("dry", 0, True, "3", "1"))

    def test_a_dry_tick_with_a_skip_that_has_no_readable_reason_is_not_rc_0(self):
        rows = self.ROWS[:3] + [{"ticket": "4", "action": "skip", "skipped": "NOT CHECKED: body unreadable"}]
        rc, _ = self.run_tool(base.Fake((0, json.dumps({"rows": rows}, indent=1))))
        self.assertEqual(rc, 2)
        self.assertRegex(self.lines[-1], base.RUN_RE % ("dry", 4, 3, 1, 2))


if __name__ == "__main__":
    unittest.main()
