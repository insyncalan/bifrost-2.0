"""Row 2189: a dangling pickup.pause link pauses (like the stop file), the clean flag of pickup_tick_run is read case-blind from the not_checked count, the docs say --apply needs no prior clean dry record, the row hold falsy values are pinned."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "..", "..", "tools")
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from bifrost import controls, kv_ledger  # noqa: E402
import pickup_path  # noqa: E402
import test_g11_controls_drivers as drv  # noqa: E402
import test_pickup_tick_run as tick  # noqa: E402


class Pause(unittest.TestCase):
    def dangling(self, live=True):
        ctl = drv.folder(self, live=live)
        os.symlink(os.path.join(ctl, "no-such-target"), os.path.join(ctl, "pickup.pause"))
        return ctl

    def test_a_dangling_pause_symlink_pauses(self):
        ctl = self.dangling()
        verdict, lines = controls.pause_view(ctl, "pickup")
        self.assertEqual(verdict, "unreadable")      # counted as paused (NOT CHECKED), like any pause file that cannot be read
        self.assertTrue(lines and "NOT CHECKED" in lines[0], lines)
        out, err = io.StringIO(), io.StringIO()
        boom = mock.Mock(side_effect=AssertionError("opened"))
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(pickup_path, "_dume_client", boom), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pickup_path.main(["1", "--kv", "--apply", "--quote", "q", "--controls", ctl])
        self.assertEqual((rc, boom.call_count), (2, 0))      # 0 KV opens, 0 writes, 0 orders
        self.assertEqual(controls.pause_view(self.dangling(live=False), "pickup"), ("run", ["WOULD PAUSE pickup"]))      # shadow still only reports

    def test_resume_lifts_a_dangling_pause_link_and_pause_is_a_noop_on_it(self):
        ctl = self.dangling()
        link = os.path.join(ctl, "pickup.pause")
        rc, lines = controls.pause(ctl, "pickup", "ann", "why", True, "2026-12-07 16:00")
        self.assertEqual((rc, os.path.islink(link)), (0, True))      # already paused, link untouched, no target created
        self.assertFalse(os.path.exists(os.path.join(ctl, "no-such-target")))
        rc, lines = controls.pause(ctl, "pickup", "ann", "why", True, "2026-12-07 16:00", resume=True)
        self.assertEqual((rc, os.path.lexists(link)), (0, False), lines)      # the link is gone

    def test_valid_pause_and_stop_files_still_pause(self):
        self.assertEqual(controls.pause_view(drv.folder(self, live=True, pickup_pause=drv.pause_text("ann", "w")), "pickup"), ("paused", ["pickup paused by ann: w"]))
        self.assertEqual(controls.pause_view(drv.folder(self, live=True, pickup_pause=""), "pickup")[0], "unreadable")      # an empty file pauses (NOT CHECKED), as today
        self.assertEqual(controls.pause_view(drv.folder(self, live=True), "pickup"), ("run", []))
        st = tempfile.TemporaryDirectory()
        self.addCleanup(st.cleanup)
        open(os.path.join(st.name, "pickup-tick.stop"), "w").write("x")
        q = os.path.join(st.name, "q.json")
        open(q, "w").write('["1"]')
        lines = []
        fake = tick.Fake()
        rc = tick.tool().main(["--state-dir", st.name, "--checkout", "/x/co", "--queue", q, "--quote", tick.WORDS], run=fake, now=tick.NOW, out=lines.append)
        self.assertEqual(fake.calls, [])      # nothing ran
        self.assertEqual(lines, [tick.STOP_LINE % os.path.join(st.name, "pickup-tick.stop")])
        self.assertEqual(rc, 0)


class Clean(tick.Base):
    def test_the_clean_flag_is_parsed_from_the_structured_result(self):
        for text in ("NOT CHECKED: x\n" + tick.DOC, "not checked: x\n" + tick.DOC, "Not Checked: x\n" + tick.DOC, "refused: x\n" + tick.DOC):
            self.run_tool(tick.Fake((0, text)))
            self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (0, False), text)
        self.run_tool(tick.Fake((0, tick.DOC)))
        self.assertEqual((self.log()[-1]["rc"], self.log()[-1]["clean"]), (0, True))
        self.assertEqual(tick.tool().not_checked_count("NOT CHECKED: a\nnot checked: b\nrefused: c\nok"), 3)


class Docs(unittest.TestCase):
    def test_the_docs_say_apply_needs_no_prior_clean_dry_record(self):
        doc = tick.tool().__doc__
        self.assertRegex(doc, r"LIMIT: --apply needs no prior clean dry record")
        with open(os.path.join(TOOLS, "pickup_cron.sh")) as f:
            self.assertRegex(f.read(), r"LIMIT: --apply needs no prior clean dry record")
        with open(os.path.join(TOOLS, "pickup_cron.sh")) as f:
            self.assertNotRegex(f.read().splitlines()[1], r"after 3 clean dry runs")


class Hold(unittest.TestCase):
    def test_the_row_hold_falsy_values_are_not_held_pinned(self):
        ctl = drv.folder(self, live=True)
        for v in (0, False, None, "", []):
            self.assertEqual(controls.hold_view(ctl, {"1": {"hold": v}}, ["1"]), ({}, []), repr(v))
        for v in ("false", "0", " ", ["x"], 1, True):
            held, lines = controls.hold_view(ctl, {"1": {"hold": v}}, ["1"])
            self.assertEqual((list(held), lines), (["1"], []), repr(v))


if __name__ == "__main__":
    unittest.main()
