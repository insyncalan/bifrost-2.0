"""Row 2359: tools/merged_to_5.py --kv --apply opens its write handle with a Dum-E stage_sender (as build_progress_tick does since row 2328), so the stage move 4 -> 5 of a merged PR's ticket
is ONE ledger.correct request and no longer QueueUnreachable (kv_ledger refuses a stage change without a sender, row 2276). A dry run opens with no sender and loads no client; an
injected opener (the tests' own) is used as given. Fakes only: no network, no queue."""
import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import build_progress_tick  # noqa: E402
import merged_to_5  # noqa: E402
import ready_fix_tick  # noqa: E402
import kvfake_merge as fk  # noqa: E402

kv_ledger = fk.kv_ledger


class Rig(unittest.TestCase):
    def setUp(self):
        self.opened, self.loaded, self.moves = [], [], []
        self.kvl = SimpleKV(self.moves)

    def open_live(self, by, wo_dir=None, stage_sender=None):
        self.opened.append((by, stage_sender))
        return self.kvl

    def load(self):
        self.loaded.append(1)
        return lambda *a, **k: {"status": "done"}

    def main(self, apply, load=None, opener=None):
        with mock.patch.object(kv_ledger, "open_live", self.open_live), mock.patch.object(ready_fix_tick, "load_dume", load or self.load), \
                mock.patch.object(merged_to_5, "_load_many", lambda files: ([], 0, 0)), \
                mock.patch("sys.stdout", new=io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()):
            return merged_to_5.main(["--kv", "--prs", "x.json"] + (["--apply"] if apply else []), opener=opener)


class SimpleKV:
    guard = object()

    def __init__(self, moves):
        self.moves = moves

    def rows(self):
        return {}

    def close(self):
        pass


class StageSender(Rig):
    def test_apply_opens_with_a_dume_stage_sender_for_the_merged_to_5_user(self):
        self.assertEqual(self.main(True), 0)
        self.assertEqual([by for by, _s in self.opened], [merged_to_5.NAME])
        self.assertIsNotNone(self.opened[0][1])
        self.assertEqual(self.loaded, [1])

    def test_the_sender_sends_one_ledger_correct_with_the_tower_requester(self):
        calls = []

        def load():
            return lambda op, repo, target, payload, requester, key, reason="", wait=90, retry_sleep=3: calls.append((op, requester)) or {"status": "done"}
        self.main(True, load=load)
        sender = self.opened[0][1]
        self.assertIsNotNone(sender)
        sender("ledger.correct", "10", {"stage": 5, "sub_state": None, "fields": {}, "if_rev": 1}, "k-10-1", "merged-to-5", "r")
        self.assertEqual(calls, [("ledger.correct", build_progress_tick.REQUESTER)])

    def test_dry_run_opens_with_no_sender_and_loads_no_client(self):
        self.main(False)      # rc 2: the fake guard has no stage7_check, a dry run it did not check is not trusted; only the open is asserted
        self.assertEqual((self.opened, self.loaded), ([(merged_to_5.NAME, None)], []))

    def test_a_client_that_cannot_be_loaded_is_not_checked_and_nothing_is_opened(self):
        def no_client():
            raise kv_ledger.NotChecked("NOT CHECKED: the tower dume_cli.py is not in /x: Dum-E cannot be reached")
        self.assertEqual(self.main(True, load=no_client), 2)
        self.assertEqual(self.opened, [])

    def test_an_injected_opener_is_used_as_given(self):
        self.assertEqual(self.main(True, opener=lambda name: self.kvl), 0)
        self.assertEqual((self.opened, self.loaded), ([], []))


if __name__ == "__main__":
    unittest.main()
