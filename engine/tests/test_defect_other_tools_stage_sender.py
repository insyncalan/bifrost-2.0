"""Row 2361: the tools that move a stage on the live KV open their write handle with a Dum-E stage_sender (as build_progress_tick does since row 2328, merged_to_5 since 2359,
pickup_path since 2360), so a stage move is ONE queue request and no longer QueueUnreachable (kv_ledger refuses a stage change without a sender, row 2276). One shared helper
(tools/kv_write_open.py) = kv_ledger.open_live + build_progress_tick.dume_stage_sender + ready_fix_tick.load_dume; used under --apply only, a client that cannot be loaded is
NOT CHECKED on stderr and the tool exits 2 before anything is opened. A dry run opens as before (cli_open) and loads no client. Fakes only: open_live and cli_open are recorders
that answer None (the tool then exits 2 at once: nothing is read, nothing is moved), no network, no queue."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "..")
sys.path.insert(0, HERE)
sys.path.insert(0, ENGINE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import back_move, cutover, kv_ledger, seed_stage  # noqa: E402
import build_progress_tick  # noqa: E402
import exit_tick  # noqa: E402
import merge_failed_tick  # noqa: E402
import merge_tick  # noqa: E402
import ready_fix_tick  # noqa: E402
import reentry_tick  # noqa: E402
import release_tick  # noqa: E402
import rework_tick  # noqa: E402


class Rig(unittest.TestCase):
    def setUp(self):
        self.opened, self.cli, self.loaded = [], [], []
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def f(self, name, obj):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w") as fh:
            json.dump(obj, fh)
        return p

    def empty(self, name):
        p = os.path.join(self.tmp.name, name)
        open(p, "w").close()
        return p

    def open_live(self, by, wo_dir=None, stage_sender=None):
        self.opened.append((by, stage_sender))
        return None

    def cli_open(self, by, *a, **k):
        self.cli.append(by)
        return None

    def load(self):
        self.loaded.append(1)
        return lambda *a, **k: {"status": "done"}

    def run_tool(self, fn, argv, load=None):
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(kv_ledger, "cli_open", self.cli_open), \
                mock.patch.object(ready_fix_tick, "load_dume", load or self.load), \
                mock.patch("sys.stdout", new=io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()) as err:
            rc = fn(argv)
        return rc, err.getvalue()

    def assert_apply_has_a_sender(self, fn, argv, by):
        rc, _ = self.run_tool(fn, argv)
        self.assertEqual(rc, 2)
        self.assertEqual([b for b, _s in self.opened], [by], (self.opened, self.cli))
        self.assertIsNotNone(self.opened[0][1], "no stage_sender: a stage move would be QueueUnreachable")
        self.assertEqual((self.loaded, self.cli), ([1], []))

    def assert_dry_has_no_sender(self, fn, argv, by):
        rc, _ = self.run_tool(fn, argv)
        self.assertEqual(rc, 2)
        self.assertEqual((self.cli, self.opened, self.loaded), ([by], [], []), "a dry run opens with cli_open and loads no client")


class SharedHelper(Rig):
    def test_the_shared_helper_has_a_stage_sender(self):      # AP1
        import kv_write_open
        calls = []

        def load():
            self.loaded.append(1)
            return lambda op, repo, target, payload, requester, key, reason="", wait=90, retry_sleep=3: calls.append((op, requester)) or {"status": "done"}
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(ready_fix_tick, "load_dume", load):
            kv_write_open.open_for_write("some-tool")
        self.assertEqual([b for b, _s in self.opened], ["some-tool"])
        sender = self.opened[0][1]
        self.assertIsNotNone(sender)
        sender("ledger.correct", "10", {"stage": 5, "sub_state": None, "fields": {}, "if_rev": 1}, "k-10-1", "some-tool", "r")
        self.assertEqual(calls, [("ledger.correct", build_progress_tick.REQUESTER)])      # ONE request, through the tower client, with the tower requester
        self.assertEqual(self.loaded, [1])

    def test_a_client_that_cannot_be_loaded_is_not_checked_and_nothing_is_opened(self):      # AP1
        import kv_write_open

        def no_client():
            raise kv_ledger.NotChecked("NOT CHECKED: the tower dume_cli.py is not in /x: Dum-E cannot be reached")
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(ready_fix_tick, "load_dume", no_client), mock.patch("sys.stderr", new=io.StringIO()) as err:
            self.assertIsNone(kv_write_open.open_for_write("some-tool"))
        self.assertEqual(self.opened, [])
        self.assertIn("NOT CHECKED", err.getvalue())


class ApplyHandles(Rig):
    def test_merge_tick_apply_handle_has_a_stage_sender(self):      # AP2: merge_tick has no dry mode: every --kv run is a live writer
        self.assert_apply_has_a_sender(merge_tick.main, ["--kv", "--events", self.f("e.json", [])], merge_tick.NAME)

    def test_rework_tick_apply_handle_has_a_stage_sender(self):      # AP3
        argv = ["--kv", "--prs", self.f("p.json", []), "--outbox", os.path.join(self.tmp.name, "o.db")]
        self.assert_apply_has_a_sender(rework_tick.main, argv + ["--apply"], "rework_tick")
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(rework_tick.main, argv, "rework_tick")

    def test_exit_tick_kv_apply_handle_has_a_stage_sender(self):      # AP4
        argv = ["--kv", "--runlog", self.empty("r.jsonl"), "--outbox", os.path.join(self.tmp.name, "o.db"), "--done", os.path.join(self.tmp.name, "d.json")]
        self.assert_apply_has_a_sender(exit_tick.main, argv + ["--apply"], "exit-tick")
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(exit_tick.main, argv, "exit-tick")

    def test_reentry_tick_apply_handle_has_a_stage_sender(self):      # AP5
        argv = ["--kv", "--queue", self.f("q.json", []), "--facts", self.f("fa.json", {})]
        self.assert_apply_has_a_sender(reentry_tick.main, argv + ["--apply"], "reentry-tick")
        self.opened.clear(), self.loaded.clear()
        rc, _ = self.run_tool(reentry_tick.main, argv)      # dry: open_live without a sender, no client
        self.assertEqual((self.loaded, [(b, s) for b, s in self.opened]), ([], [("reentry-tick", None)]))

    def test_release_tick_apply_handle_has_a_stage_sender(self):      # AP6
        argv = ["--kv", "--cut", self.f("c.json", {"tag": "v1.0.0", "skipped": True}), "--state", self.f("s.json", {})]
        self.assert_apply_has_a_sender(release_tick.main, argv + ["--send", os.path.join(self.tmp.name, "send.jsonl"), "--apply"], "release-tick")
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(release_tick.main, argv, "release-tick")

    def test_merge_failed_tick_apply_handle_has_a_stage_sender(self):      # AP7
        argv = ["--kv", "--events", self.f("e.json", [])]
        self.assert_apply_has_a_sender(merge_failed_tick.main, argv + ["--apply"], merge_failed_tick.NAME)
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(merge_failed_tick.main, argv, merge_failed_tick.NAME)

    def test_back_move_apply_handle_has_a_stage_sender(self):      # AP8
        argv = ["--kv", "--ticket", "10", "--to", "3"]
        self.assert_apply_has_a_sender(back_move.main, argv + ["--apply"], "back-move")
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(back_move.main, argv, "back-move")

    def test_seed_stage_apply_handle_has_a_stage_sender(self):      # AP9
        argv = ["--kv", "--items", self.f("i.json", [])]
        self.assert_apply_has_a_sender(seed_stage.main, argv + ["--apply"], "seed-stage")
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(seed_stage.main, argv, "seed-stage")

    def test_cutover_apply_handle_has_a_stage_sender(self):      # AP10
        argv = [self.f("rows.json", []), "--kv"]
        self.assert_apply_has_a_sender(cutover.main, argv + ["--apply"], "cutover")
        self.opened.clear(), self.loaded.clear(), self.cli.clear()
        self.assert_dry_has_no_sender(cutover.main, argv, "cutover")


class ReadOnly(unittest.TestCase):
    def test_drift_daily_stays_read_only_and_is_listed(self):      # AP11
        src = open(os.path.join(HERE, "..", "..", "tools", "drift_daily.py")).read()
        for needle in (".move(", "send_stage", "stage_sender", "kv_write_open"):
            self.assertNotIn(needle, src, "drift_daily moves no stage: it stays on cli_open")
        rel = open(os.path.join(HERE, "..", "..", "tools", "release_tick.py")).read()
        self.assertIn('kvl = kv_ledger.cli_open("release-tick")', rel)      # the published-check path (run_kv, live=False, no writer) keeps cli_open: it moves no stage


if __name__ == "__main__":
    unittest.main()
